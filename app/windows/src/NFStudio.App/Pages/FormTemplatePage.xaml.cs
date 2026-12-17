using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-34 形态模板与样例库 Studio 页（静态面）：经 FormTemplateService 调同一 core op
/// form-template-list/show/start、form-sample-list/show/verify/open/export。
/// 以形态为 key 的模板卡片 + 完整样例卡片（内嵌真实订单/文档/build/expected），
/// 「以此形态开一单」→ form-template-start（需勾选确认；模板只读不改；显示新订单 id/path 并可跳订单列表）；
/// 样例可打开（写 store，不覆盖不同旧单）/ 验证（真实 can-build + 临时 export 比对 sha）/ 导出（写文件+manifest，需确认）。
/// 键盘：列表回车加载详情；按钮 AccessKey；读屏：AutomationProperties.Name + LiveSetting；状态文字化不只颜色。
/// 本机 WinUI 构建/UI smoke 未实跑，方案 §10 如实登记。
/// </summary>
public sealed partial class FormTemplatePage : Page
{
    private bool _loading;
    private JsonArray _templates = new();
    private JsonArray _samples = new();

    public FormTemplatePage()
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

    private static bool B(JsonNode? n) =>
        n is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查模板/样例输入与数据根");

    private void ClearErrors()
    {
        ErrorText.Text = "";
        IssueList.Items.Clear();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.FormTemplates?.Root ?? "(未就绪)") +
            " · 来源：builtin 模板/样例 + <root>/domain_packs/installed/<pack>/{templates,samples}/*.json（source/pack/path/digest 可追）";
        RefreshAll();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void RefreshAll()
    {
        if (AppServices.FormTemplates is null)
        {
            StatusText.Text = "形态模板服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        _loading = true;
        ClearErrors();
        TemplateList.Items.Clear();
        SampleList.Items.Clear();
        TemplateDetailText.Text = "";
        SampleDetailText.Text = "";
        DigestText.Text = "";
        MissingText.Text = "";
        _templates = new JsonArray();
        _samples = new JsonArray();
        var tres = AppServices.FormTemplates.TemplateList();
        if (tres.Result is not JsonObject treg)
        {
            ErrorText.Text = Err(tres);
            StatusText.Text = "读取模板注册表失败（见错误与修复）";
            _loading = false;
            return;
        }
        _templates = treg["templates"] as JsonArray ?? new JsonArray();
        var missingLines = new System.Collections.Generic.List<string>();
        foreach (var t in _templates)
        {
            if (t is not JsonObject o) continue;
            var src = o["source"] as JsonObject;
            TemplateList.Items.Add(S(o["id"]) + "@" + S(o["version"]) + " · " + S(o["title"]) +
                " · form=" + S(o["form_id"]) + "@" + S(o["form_version"]) +
                " · source=" + S(src?["kind"]) + (S(src?["pack_id"]).Length > 0 && S(src?["pack_id"]) != "builtin" ? ":" + S(src?["pack_id"]) : "") +
                " · template_digest=" + Short(S(o["template_digest"])));
        }
        foreach (var c in (treg["conflicts"] as JsonArray) ?? new JsonArray())
            if (c is JsonObject co) TemplateList.Items.Add("CONFLICT [" + S(co["kind"]) + "] " + S(co["id"]) + " · " + S(co["message"]) + " → 修复：" + S(co["fix"]));
        foreach (var iv in (treg["invalid"] as JsonArray) ?? new JsonArray())
            if (iv is JsonObject io) TemplateList.Items.Add("INVALID " + S(io["path"]) + " · [" + S(io["code"]) + "] " + S(io["message"]) + " → 修复：" + S(io["fix"]));
        foreach (var m in (treg["forms_without_template"] as JsonArray) ?? new JsonArray())
            if (m is JsonObject mo) missingLines.Add("缺模板：形态 " + S(mo["form_id"]) + "@" + S(mo["form_version"]) + "（可放 <root>/domain_packs/installed/<pack>/templates/*.json）");
        var sres = AppServices.FormTemplates.SampleList();
        if (sres.Result is not JsonObject sreg)
        {
            ErrorText.Text = Err(sres);
            StatusText.Text = "读取样例注册表失败（见错误与修复）";
            MissingText.Text = string.Join(" · ", missingLines);
            _loading = false;
            return;
        }
        _samples = sreg["samples"] as JsonArray ?? new JsonArray();
        foreach (var s in _samples)
        {
            if (s is not JsonObject o) continue;
            var src = o["source"] as JsonObject;
            SampleList.Items.Add(S(o["id"]) + " · " + S(o["title"]) + " · form=" + S(o["form_id"]) +
                " · template=" + S(o["template_id"]) + " · order=" + S(o["order_id"]) +
                " · formats=" + S(o["expected"] is JsonObject ex ? ex["export_formats"] : null) +
                " · sample_digest=" + Short(S(o["sample_digest"])) + " · source=" + S(src?["kind"]));
        }
        foreach (var c in (sreg["conflicts"] as JsonArray) ?? new JsonArray())
            if (c is JsonObject co) SampleList.Items.Add("CONFLICT [" + S(co["kind"]) + "] " + S(co["id"]) + " · " + S(co["message"]) + " → 修复：" + S(co["fix"]));
        foreach (var iv in (sreg["invalid"] as JsonArray) ?? new JsonArray())
            if (iv is JsonObject io) SampleList.Items.Add("INVALID " + S(io["path"]) + " · [" + S(io["code"]) + "] " + S(io["message"]) + " → 修复：" + S(io["fix"]));
        foreach (var m in (sreg["forms_without_sample"] as JsonArray) ?? new JsonArray())
            if (m is JsonObject mo) missingLines.Add("缺样例：形态 " + S(mo["form_id"]) + "@" + S(mo["form_version"]));
        foreach (var m in (sreg["templates_without_sample"] as JsonArray) ?? new JsonArray())
            if (m is JsonObject mo) missingLines.Add("缺样例：模板 " + S(mo["template_id"]) + "@" + S(mo["version"]));
        MissingText.Text = string.Join(" · ", missingLines);
        DigestText.Text = "templates registry_digest=" + S(treg["registry_digest"]) +
            " · templates=" + _templates.Count + " · conflicts=" + S(treg["counts"] is JsonObject tc ? tc["conflicts"] : null) + " · invalid=" + S(treg["counts"] is JsonObject tc2 ? tc2["invalid"] : null) +
            " · samples registry_digest=" + S(sreg["registry_digest"]) +
            " · samples=" + _samples.Count + " · conflicts=" + S(sreg["counts"] is JsonObject sc ? sc["conflicts"] : null) + " · invalid=" + S(sreg["counts"] is JsonObject sc2 ? sc2["invalid"] : null);
        StatusText.Text = "已加载：templates=" + _templates.Count + " · samples=" + _samples.Count +
            "（只读；选模板可看 units/starter，勾选确认后可「以此形态开一单」；样例可打开/验证/导出）";
        _loading = false;
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshAll();

    private string SelectedTemplateId()
    {
        var idx = TemplateList.SelectedIndex;
        if (idx < 0 || idx >= _templates.Count) return "";
        return _templates[idx] is JsonObject o ? S(o["id"]) : "";
    }

    private string SelectedSampleId()
    {
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) return "";
        return _samples[idx] is JsonObject o ? S(o["id"]) : "";
    }

    private void OnTemplateKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { OnShowTemplate(sender, e); e.Handled = true; }
    }

    private void OnSampleKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { OnShowSample(sender, e); e.Handled = true; }
    }

    private void OnTemplateSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading) return;
        var idx = TemplateList.SelectedIndex;
        if (idx < 0 || idx >= _templates.Count) return;
        ShowTemplateFor(idx);
    }

    private void OnSampleSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading) return;
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) return;
        ShowSampleFor(idx);
    }

    private void OnShowTemplate(object sender, RoutedEventArgs e)
    {
        var idx = TemplateList.SelectedIndex;
        if (idx < 0 || idx >= _templates.Count) { StatusText.Text = "请先选择一个模板（CONFLICT/INVALID/缺模板行不可起手）"; return; }
        ShowTemplateFor(idx);
    }

    private void ShowTemplateFor(int idx)
    {
        if (AppServices.FormTemplates is null) return;
        var id = _templates[idx] is JsonObject so ? S(so["id"]) : "";
        if (id.Length == 0) return;
        ClearErrors();
        var res = AppServices.FormTemplates.TemplateShow(id);
        if (res.Result is not JsonObject r || r["template"] is not JsonObject t)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取模板详情失败";
            return;
        }
        var src = t["source"] as JsonObject;
        var st = t["starter"] as JsonObject;
        var sb = new System.Text.StringBuilder();
        sb.Append("模板 " + S(t["id"]) + "@" + S(t["version"]) + " · " + S(t["title"]) + "\n");
        sb.Append("所属形态=" + S(t["form_id"]) + "@" + S(t["form_version"]) + " · form_digest=" + S(t["form_digest"]) + " · template_digest=" + S(t["template_digest"]) + "\n");
        sb.Append("来源=" + S(src?["kind"]) + ":" + S(src?["pack_id"]) + " · path=" + S(src?["path"]) + "\n");
        sb.Append("starter.title=" + S(st?["title"]) + " · target_formats=" + S(st?["target_formats"]) + " · recipe=" + S(st?["recipe_id"]) + "@" + S(st?["recipe_version"]) + "\n");
        sb.Append("填写单元（按形态顺序）：\n");
        foreach (var u in (t["units"] as JsonArray) ?? new JsonArray())
            if (u is JsonObject uo) sb.Append("  - " + S(uo["unit_id"]) + "（required=" + S(uo["required"]) + "）：" + S(uo["prompt"]) + "\n");
        var fc = r["form_check"] as JsonObject;
        sb.Append("form_check: passed=" + S(fc?["passed"]) + " · check_digest=" + S(fc?["check_digest"]) + "\n");
        sb.Append("关联样例：");
        var sms = r["samples"] as JsonArray ?? new JsonArray();
        var parts = new System.Collections.Generic.List<string>();
        foreach (var sm in sms) if (sm is JsonObject smo) parts.Add(S(smo["id"]) + "(" + Short(S(smo["sample_digest"])) + ")");
        sb.Append(parts.Count == 0 ? "（无：缺样例显式提示）" : string.Join(", ", parts));
        TemplateDetailText.Text = sb.ToString();
        StatusText.Text = "模板详情已加载：" + id + "（只读；勾选确认后可按此形态开一单）";
        DigestText.Text = "template_digest=" + S(t["template_digest"]) + " · registry_digest=" + S(r["registry_digest"]);
    }

    private void ShowSampleFor(int idx)
    {
        if (AppServices.FormTemplates is null) return;
        var id = _samples[idx] is JsonObject so ? S(so["id"]) : "";
        if (id.Length == 0) return;
        ClearErrors();
        var res = AppServices.FormTemplates.SampleShow(id);
        if (res.Result is not JsonObject r || r["sample"] is not JsonObject s)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取样例详情失败";
            return;
        }
        var order = s["order"] as JsonObject;
        var orig = order?["form_origin"] as JsonObject;
        var exp = s["expected"] as JsonObject;
        var sb = new System.Text.StringBuilder();
        sb.Append("样例 " + S(s["id"]) + " · " + S(s["title"]) + "\n");
        sb.Append("form=" + S(s["form_id"]) + "@" + S(s["form_version"]) + " · template=" + S(s["template_id"]) + " · template_digest=" + S(s["template_digest"]) + " · sample_digest=" + S(s["sample_digest"]) + "\n");
        sb.Append("order=" + S(order?["id"]) + " · state=" + S(order?["state"]) + " · title=" + S(order?["title"]) +
            " · delivery_form=" + S((order?["delivery_form"] as JsonObject)?["id"]) + " · inputs=" + ((order?["inputs"] as JsonArray)?.Count ?? 0) + "\n");
        sb.Append("form_origin: kind=" + S(orig?["kind"]) + " · template=" + S(orig?["template_id"]) + "@" + S(orig?["template_version"]) + " · template_digest=" + S(orig?["template_digest"]) + "\n");
        sb.Append("document: " + S((s["document"] as JsonObject)?["title"]) + " · markdown 字数=" + S((s["document"] as JsonObject)?["markdown"]).Length + "\n");
        sb.Append("expected: form_check=" + S(exp?["form_check"]) + " · can_build=" + S(exp?["can_build"]) + " · export_formats=" + S(exp?["export_formats"]) + "\n");
        foreach (var o in (exp?["outputs"] as JsonArray) ?? new JsonArray())
            if (o is JsonObject oo) sb.Append("  output " + S(oo["format"]) + " name=" + S(oo["name"]) + " bytes=" + S(oo["bytes"]) + " sha256=" + S(oo["sha256"]) + "\n");
        SampleDetailText.Text = sb.ToString();
        StatusText.Text = "样例详情已加载：" + id + "（只读；可打开/验证；导出与打开需勾选确认）";
        DigestText.Text = "sample_digest=" + S(s["sample_digest"]) + " · registry_digest=" + S(r["registry_digest"]);
    }

    private void OnShowSample(object sender, RoutedEventArgs e)
    {
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) { StatusText.Text = "请先选择一个样例（CONFLICT/INVALID 行不可用）"; return; }
        ShowSampleFor(idx);
    }

    private bool RequireConfirm(string what)
    {
        if (ConfirmCheck.IsChecked == true) return true;
        StatusText.Text = "需确认：" + what + " 是写操作——请先勾选「我确认写入」（模板/样例只读，不被修改；写需 consent + edit grant）";
        return false;
    }

    private void OnStartFromTemplate(object sender, RoutedEventArgs e)
    {
        if (AppServices.FormTemplates is null) { StatusText.Text = "服务未就绪"; return; }
        var id = SelectedTemplateId();
        if (id.Length == 0) { StatusText.Text = "请先选择一个可用模板（CONFLICT/INVALID/缺模板行不可起手）"; return; }
        ClearErrors();
        if (!RequireConfirm("以此形态开一单")) return;
        var res = AppServices.FormTemplates.TemplateStart(id, true);
        if (res.Result is not JsonObject r)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "开单失败（见错误与修复；不会留下半成品订单）";
            return;
        }
        StatusText.Text = "已以此形态开一单：order_id=" + S(r["order_id"]) + " · path=" + S(r["path"]) +
            " · delivery_form=" + S(r["form_id"]) + "@" + S(r["form_version"]) + " · 模板只读未改（可点「打开订单列表」查看/继续）";
        DigestText.Text = "order_id=" + S(r["order_id"]) + " · template_digest=" + S(r["template_digest"]) +
            " · form_digest=" + S(r["form_digest"]) + " · path=" + S(r["path"]);
    }

    private void OnOpenOrders(object sender, RoutedEventArgs e)
    {
        Frame.Navigate(typeof(OrdersPage));
    }

    private void OnOpenSample(object sender, RoutedEventArgs e)
    {
        if (AppServices.FormTemplates is null) { StatusText.Text = "服务未就绪"; return; }
        var id = SelectedSampleId();
        if (id.Length == 0) { StatusText.Text = "请先选择一个可用样例"; return; }
        ClearErrors();
        if (!RequireConfirm("打开样例（写入订单 store）")) return;
        var res = AppServices.FormTemplates.SampleOpen(id, true);
        if (res.Result is not JsonObject r)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "打开样例失败（不覆盖内容不同的旧单；不改样例）";
            return;
        }
        StatusText.Text = (B(r["already"]) ? "样例订单已存在（already，幂等，未覆盖）：" : "已打开样例订单：") +
            S(r["order_id"]) + " → " + S(r["path"]) + "（可点「打开订单列表」或 nf order show）";
        DigestText.Text = "sample_digest=" + S(r["sample_digest"]) + " · order_id=" + S(r["order_id"]) + " · path=" + S(r["path"]);
    }

    private void OnVerifySample(object sender, RoutedEventArgs e)
    {
        if (AppServices.FormTemplates is null) { StatusText.Text = "服务未就绪"; return; }
        var id = SelectedSampleId();
        if (id.Length == 0) { StatusText.Text = "请先选择一个可用样例"; return; }
        ClearErrors();
        StatusText.Text = "正在验证样例（只读：真实 order-check + can-build + 临时 export 比对 expected）…";
        var res = AppServices.FormTemplates.SampleVerify(id);
        if (res.Result is not JsonObject r)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "样例验证失败（见错误与修复）";
            return;
        }
        var passed = B(r["passed"]);
        var op = r["open"] as JsonObject;
        var fc = r["form_check"] as JsonObject;
        var cb = r["can_build"] as JsonObject;
        var ex = r["export"] as JsonObject;
        foreach (var it in (r["issues"] as JsonArray) ?? new JsonArray())
            if (it is JsonObject io) IssueList.Items.Add("[" + S(io["code"]) + "] path=" + S(io["path"]) + " · " + S(io["message"]) + " → 修复：" + S(io["fix"]));
        var sb = new System.Text.StringBuilder();
        sb.Append("样例验证 " + S(r["sample_id"]) + "：" + (passed ? "通过" : "不通过") + "\n");
        sb.Append("open: valid=" + S(op?["valid"]) + " · order=" + S(op?["order_id"]) + " · title=" + S(op?["title"]) + " · state=" + S(op?["state"]) + " · form=" + S((op?["delivery_form"] as JsonObject)?["id"]) + "\n");
        sb.Append("form_check: passed=" + S(fc?["passed"]) + " · check_digest=" + S(fc?["check_digest"]) + "\n");
        sb.Append("can_build: verdict=" + S(cb?["verdict"]) + " · passed=" + S(cb?["passed"]) + " · witness=" + S(cb?["witness_present"]) + " · can_build_digest=" + S(cb?["can_build_digest"]) + "\n");
        sb.Append("export: passed=" + S(ex?["passed"]) + "\n");
        foreach (var f in (ex?["formats"] as JsonArray) ?? new JsonArray())
            if (f is JsonObject fo) sb.Append("  " + S(fo["format"]) + " ok=" + S(fo["ok"]) + " · actual_sha256=" + S(fo["actual_sha256"]) + " · bytes=" + S(fo["actual_bytes"]) + " · manifest_sha256=" + S(fo["manifest_sha256"]) + " · expected_matches=" + S(fo["expected_matches"]) + "\n");
        TemplateDetailText.Text = sb.ToString();
        StatusText.Text = passed ? "样例验证通过：可打开 + form-check + 真实 can-build + 真实导出与 expected 一致" : "样例验证不通过（issues=" + ((r["issues"] as JsonArray)?.Count ?? 0) + "；见列表与修复）";
        DigestText.Text = "verify_digest=" + S(r["verify_digest"]) + " · sample_digest=" + S(r["sample_digest"]) + " · can_build_digest=" + S(cb?["can_build_digest"]);
        if (!passed && ErrorText.Text.Length == 0) ErrorText.Text = "样例验证不通过：NF-FT-015（按 issues 的 path/fix 修样例/文档/build 或重建 expected）";
    }

    private void OnExportSample(object sender, RoutedEventArgs e)
    {
        if (AppServices.FormTemplates is null) { StatusText.Text = "服务未就绪"; return; }
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) { StatusText.Text = "请先选择一个可用样例"; return; }
        var id = SelectedSampleId();
        var s = _samples[idx] as JsonObject;
        var exp = s?["expected"] as JsonObject;
        var fmts = exp?["export_formats"] as JsonArray;
        var fmt = fmts is { Count: > 0 } ? S(fmts[0]) : "md";
        ClearErrors();
        if (!RequireConfirm("导出样例")) return;
        StatusText.Text = "正在导出样例 " + id + " → " + fmt + "（真实 export，校验文件/manifest/expected）…";
        var res = AppServices.FormTemplates.SampleExport(id, fmt, true);
        if (res.Result is not JsonObject r)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "导出样例失败（不假报成功；见错误与修复）";
            return;
        }
        var sb = new System.Text.StringBuilder();
        sb.Append("样例导出成功：" + S(r["sample_id"]) + " → " + S(r["out_dir"]) + " · format=" + S(r["format"]) + " · expected_matches=" + S(r["expected_matches"]) + "\n");
        sb.Append("manifest: " + S(r["manifest_path"]) + " · manifest_sha256=" + S(r["manifest_sha256"]) + "\n");
        foreach (var f in (r["files"] as JsonArray) ?? new JsonArray())
            if (f is JsonObject fo) sb.Append("  " + S(fo["name"]) + " · sha256=" + S(fo["sha256"]) + " · bytes=" + S(fo["bytes"]) + " · path=" + S(fo["path"]) + "\n");
        SampleDetailText.Text = sb.ToString();
        StatusText.Text = "样例导出成功：文件+manifest 已落盘（expected_matches=" + S(r["expected_matches"]) + "）";
        DigestText.Text = "export_digest=" + S(r["export_digest"]) + " · manifest_sha256=" + S(r["manifest_sha256"]) + " · sample_digest=" + S(r["sample_digest"]) + " · out_dir=" + S(r["out_dir"]);
    }
}
