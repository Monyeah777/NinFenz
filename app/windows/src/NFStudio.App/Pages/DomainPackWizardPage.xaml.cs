using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-17 域包制作向导 Studio 页面：表单（域/类别/标题/前缀/计数）→ 只读查重建议 → 生成完整草案
/// （protocol/modules/pipelines/assets/samples/README）或从现有包复制 → 预览（编号/模板 digest/provenance/文件）
/// → 编辑（改后旧校验失效 stale）→ 实跑既有校验器（issues path/fix 文字）→ 勾选确认 → 本地安装。
/// 状态一律文字+数字（不只靠颜色），控件均带 AutomationProperties.Name，可纯键盘操作；读屏可读。
/// UI smoke / WinUI 构建 / 读屏实跑未跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class DomainPackWizardPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private JsonObject? _doc;
    private string _id = "";
    private readonly List<string> _ids = new();
    private readonly List<JsonObject> _files = new();

    public DomainPackWizardPage()
    {
        InitializeComponent();
    }


    private static int I(JsonNode? node)
    {
        try { return node?.GetValue<int>() ?? 0; } catch { return 0; }
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.DomainPackWizards?.Root ?? "(未就绪)") +
            " · 草案存 domain_packs/drafts/<dpd_id>.json；本地库 domain_packs/installed/<pack_id>/；" +
            "本地仓库视图 domain_packs/local_repo（--repo 该路径可被 V6-14 工作台选中）；community/* 源包只读。";
        if (_svc.DomainPackWizards is null)
            StatusText.Text = "域包向导服务未就绪：" + (_svc.Error ?? "请稍后重试");
        _ = LoadDraftsAsync();
    }


    private void ClearError() => ErrorText.Text = "";

    private async Task LoadDraftsAsync()
    {
        var svc = _svc.DomainPackWizards;
        if (svc is null)
        {
            ShowDraftsUnavailable();
            return;
        }
        var lease = PageOps.Begin();
        ShowDraftsLoading();
        try
        {
            // A-05: Python CLI 放到后台线程；离开页面时 PageOps 取消 token，CLI 进程被杀，迟到结果不写 UI。
            await PageOps.RunAsync(lease, ct => BackgroundWork.Run(() => svc.List(ct), ct), r =>
            {
                if (r.Result is not JsonObject doc)
                {
                    ErrorText.Text = Err(r);
                    ShowDraftsFailed(Err(r));
                    return;
                }
                DraftsList.Items.Clear();
                _ids.Clear();
                foreach (var row in (doc["drafts"] as JsonArray) ?? new JsonArray())
                {
                    if (row is not JsonObject o) continue;
                    _ids.Add(S(o["id"]));
                    DraftsList.Items.Add(S(o["id"]) + " · state=" + S(o["state"]) + " · " + S(o["pack_id"]) +
                        " · digest=" + S(o["draft_digest"])[..Math.Min(12, S(o["draft_digest"]).Length)] +
                        " · installed=" + S(o["installed"]));
                }
                if (DraftsList.Items.Count == 0) ShowDraftsEmpty(); else ShowDraftsList();
            });
        }
        catch (Exception ex)
        {
            if (PageOps.IsCurrent(lease))
            {
                App.ReportUiException(ex, "DomainPackWizardPage.LoadDrafts");
                ShowDraftsFailed(ex.Message);
            }
        }
    }

    private void OnRefreshList(object sender, RoutedEventArgs e)
    {
        ClearError();
        _ = LoadDraftsAsync();
        StatusText.Text = "正在刷新已保存草案列表（坏文件数与详情见 JSON/model，UI 仅列有效草案）。";
    }

    private void OnDraftSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = DraftsList.SelectedIndex;
        if (i < 0 || i >= _ids.Count) return;
        var svc = _svc.DomainPackWizards;
        if (svc is null) return;
        ClearError();
        var r = svc.Show(_ids[i]);
        if (r.Result is JsonObject doc) ApplyDoc(doc, "已重开草案 " + _ids[i]);
        else { ErrorText.Text = Err(r); StatusText.Text = "重开失败：" + Err(r); }
    }

    private void ApplyDoc(JsonObject doc, string prefix)
    {
        _doc = doc;
        _id = S(doc["id"]);
        _files.Clear();
        FilesList.Items.Clear();
        var state = S(doc["state"]);
        var basis = doc["basis"] as JsonObject;
        var tpl = basis?["template"] as JsonObject;
        var alloc = doc["allocation"] as JsonObject;
        var derived = doc["derived_from"] as JsonObject;
        var val = doc["validation"] as JsonObject;
        DraftIdText.Text = "草案 id：" + _id;
        StateText.Text = "state=" + state + "（draft=未校验 / validated=校验通过 / invalid=校验未通过 / stale=有修改须重验 / installed=已安装）";
        DigestText.Text = "draft_digest=" + S(doc["draft_digest"]) + " · validated_digest=" +
            (val is null ? "(未校验)" : (S(val["validated_digest"]).Length > 0 ? S(val["validated_digest"]) : "(无：未通过)"));
        TemplateText.Text = "模板：" + S(tpl?["id"]) + "@" + S(tpl?["version"]) + " · digest=" + S(tpl?["digest"]);
        AllocationText.Text = "分配：模块 " + S(alloc?["module_ids"]) + " · 管线 " + S(alloc?["pipeline_ids"]) +
            " · 资产键 " + S(alloc?["asset_keys"]) + " · 样例 " + S(alloc?["sample_ids"]);
        ProvenanceText.Text = "provenance：params_digest=" + S(derived?["params_digest"]) + " · copied_from=" +
            (S(basis?["copied_from"]) is { Length: > 2 } cf ? cf : "null") + " · tree_digest=" +
            S((basis?["copied_from"] as JsonObject)?["tree_digest"]);
        var files = (doc["files"] as JsonArray) ?? new JsonArray();
        foreach (var fn in files)
        {
            if (fn is not JsonObject fo) continue;
            _files.Add(fo);
            var dg = S(fo["digest"]);
            FilesList.Items.Add(S(fo["kind"]) + " · " + S(fo["path"]) + " · " + dg[..Math.Min(12, dg.Length)]);
        }
        CheckSummaryText.Text = "";
        IssuesList.Items.Clear();
        InstalledText.Text = "";
        InstallConfirmCheck.IsChecked = false;
        InstallButton.IsEnabled = state == "validated";
        ValidateButton.IsEnabled = state != "installed";
        EditFileButton.IsEnabled = state != "installed";
        EditTitleButton.IsEnabled = state != "installed";
        if (val is not null)
        {
            var checks = (val["checks"] as JsonArray) ?? new JsonArray();
            var parts = new List<string>();
            foreach (var c in checks)
                if (c is JsonObject co) parts.Add(S(co["name"]) + "=" + (Truth(co["ok"]) ? "ok" : "FAIL"));
            CheckSummaryText.Text = "校验：" + (Truth(val["ok"]) ? "通过" : "未通过") +
                " · issues=" + I(val["issues"] is JsonArray ia ? ia.Count : null) + " · " + string.Join(" · ", parts);
            foreach (var it in (val["issues"] as JsonArray) ?? new JsonArray())
            {
                if (it is not JsonObject io) continue;
                IssuesList.Items.Add("[" + S(io["source"]) + "] " + S(io["code"]) + " @ " + S(io["path"]) +
                    " · " + S(io["message"]) + " · 修复指引：" + S(io["fix"]));
            }
        }
        else CheckSummaryText.Text = "尚未校验：点「实跑校验」；未通过/未校验/stale 均不可安装。";
        var inst = doc["install"] as JsonObject;
        if (inst is not null)
        {
            InstalledText.Text = "已安装到本地库：" + S(inst["path"]) + " · tree_digest=" + S(inst["tree_digest"]) +
                " · local_repo=" + S(inst["local_repo"]);
            RepoText.Text = "本地仓库视图：" + S(inst["local_repo"]) +
                " · 可选：nf combine workbench catalog --repo " + S(inst["local_repo"]);
        }
        StatusText.Text = prefix + "：state=" + state + "；" + (state == "validated" ? "可勾选确认后安装。" : state == "invalid" ? "请按 issues 的 path/fix 修正后重新校验。" : state == "stale" ? "有修改，旧校验失效；请重新校验。" : state == "installed" ? "已安装；不可再改或重复安装。" : "请点「实跑校验」。");
    }

    private bool ReadInt(TextBox box, string label, out int value)
    {
        if (!int.TryParse(box.Text.Trim(), out value))
        {
            ErrorText.Text = "参数错误： " + label + " 必须是整数（当前：" + box.Text + "）· 修复指引：填 1-8 或 1-3 的整数";
            StatusText.Text = "表单校验失败：" + label + " 非整数，未调用核心。";
            return false;
        }
        return true;
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = "域包向导服务未就绪"; return; }
        if (!ReadInt(ModuleCountBox, "模块数", out var mc) || !ReadInt(PipelineCountBox, "管线数", out var pc) ||
            !ReadInt(AssetCountBox, "资产数", out var ac) || !ReadInt(SampleCountBox, "样例数", out var sc)) return;
        var r = svc.Check(DomainBox.Text.Trim(), CategoryBox.Text.Trim(), PackIdBox.Text.Trim(), ModulePrefixBox.Text.Trim(),
            VersionBox.Text.Trim(), LicenseBox.Text.Trim(), LanguageBox.Text.Trim(), DescriptionBox.Text.Trim(), mc, pc, ac, sc);
        if (r.Result is not JsonObject doc) { ErrorText.Text = Err(r); StatusText.Text = "查重请求失败：" + Err(r); return; }
        var ok = Truth(doc["ok"]);
        if (ok)
        {
            var a = doc["allocation"] as JsonObject;
            CheckResultText.Text = "查重通过（可生成）：pack=" + S(a?["pack_id"]) + " · category=" + S(a?["category"]) +
                " · modules=" + S(a?["module_ids"]) + " · pipelines=" + S(a?["pipeline_ids"]) + " · assets=" + S(a?["asset_keys"]) +
                " · 可用管线号候选=" + S((doc["suggestions"] as JsonObject)?["pipeline_ids"]);
            StatusText.Text = "编号查重通过：无冲突，可生成完整草案。";
        }
        else
        {
            var sb = new System.Text.StringBuilder();
            sb.Append("查重未通过：").Append(S(doc["message"])).Append(" · 修复指引：").Append(S(doc["fix"]));
            foreach (var c in (doc["conflicts"] as JsonArray) ?? new JsonArray())
                if (c is JsonObject co) sb.Append(" ; 冲突 ").Append(S(co["namespace"])).Append(':').Append(S(co["value"]))
                    .Append("（属 ").Append(S(co["owner"])).Append("）→ ").Append(S(co["fix"]));
            var sg = doc["suggestions"] as JsonObject;
            if (sg is not null) sb.Append(" ; 可用候选：pipeline_ids=").Append(S(sg["pipeline_ids"]))
                .Append(" · pack_ids=").Append(S(sg["pack_ids"])).Append(" · categories=").Append(S(sg["categories"]));
            CheckResultText.Text = sb.ToString();
            StatusText.Text = "编号冲突：不可继续生成；请按冲突项与候选改号后重试。";
        }
    }

    private void OnTemplates(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = "域包向导服务未就绪"; return; }
        var r = svc.Templates();
        if (r.Result is JsonObject doc)
            TemplatesText.Text = "内置模板 " + S(doc["id"]) + "@" + S(doc["version"]) + " · digest=" + S(doc["digest"]) +
                " · renderer=" + S(doc["renderer"]) + " · files=" + ((doc["files"] as JsonArray)?.Count ?? 0) + " 类 · placeholders=" + S(doc["placeholders"]);
        else { ErrorText.Text = Err(r); StatusText.Text = "读取模板失败：" + Err(r); }
    }

    private void OnNew(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = "域包向导服务未就绪"; return; }
        if (!ReadInt(ModuleCountBox, "模块数", out var mc) || !ReadInt(PipelineCountBox, "管线数", out var pc) ||
            !ReadInt(AssetCountBox, "资产数", out var ac) || !ReadInt(SampleCountBox, "样例数", out var sc)) return;
        StatusText.Text = "正在生成草案：查重并渲染模板…";
        var r = svc.New(DomainBox.Text.Trim(), CategoryBox.Text.Trim(), PackIdBox.Text.Trim(), TitleBox.Text.Trim(),
            ModulePrefixBox.Text.Trim(), VersionBox.Text.Trim(), LicenseBox.Text.Trim(), LanguageBox.Text.Trim(),
            DescriptionBox.Text.Trim(), mc, pc, ac, sc);
        if (r.Result is JsonObject doc) { ApplyDoc(doc, "已生成完整草案（6 类文件）；下一步点「实跑校验」"); _ = LoadDraftsAsync(); }
        else { ErrorText.Text = Err(r); StatusText.Text = "生成被拒：" + Err(r); }
    }

    private void OnCopy(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = "域包向导服务未就绪"; return; }
        if (SourcePackBox.Text.Trim().Length == 0) { StatusText.Text = "请先填源包名（community/<包名>）。"; return; }
        StatusText.Text = "正在从现有包复制：重写旧 id/前缀/管线/资产键 → 残留扫描 → copied_from provenance（源包只读）…";
        var r = svc.Copy(SourcePackBox.Text, CopyPackIdBox.Text.Trim(), CopyCategoryBox.Text.Trim(), CopyTitleBox.Text.Trim(),
            VersionBox.Text.Trim(), LicenseBox.Text.Trim(), LanguageBox.Text.Trim(), DescriptionBox.Text.Trim());
        if (r.Result is JsonObject doc) { ApplyDoc(doc, "已复制为新 id 草案（源包只读未改；残留旧 id=0，见校验）"); _ = LoadDraftsAsync(); }
        else { ErrorText.Text = Err(r); StatusText.Text = "复制失败（不近似复制）：" + Err(r); }
    }

    private void OnFileSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = FilesList.SelectedIndex;
        if (i < 0 || i >= _files.Count) return;
        FilePathBox.Text = S(_files[i]["path"]);
        FileContentBox.Text = S(_files[i]["content"]);
        StatusText.Text = "已载入文件 " + FilePathBox.Text + "（kind=" + S(_files[i]["kind"]) + "）到编辑框；修改后点保存会令旧校验失效。";
    }

    private void OnEditFile(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null || _id.Length == 0) { StatusText.Text = "没有已打开的草案。"; return; }
        if (FilePathBox.Text.Trim().Length == 0) { StatusText.Text = "请先在文件清单选中或填写要改的 path。"; return; }
        var r = svc.EditFile(_id, FilePathBox.Text, FileContentBox.Text ?? "");
        if (r.Result is JsonObject doc) ApplyDoc(doc, "已保存文件修改：旧 validation 已失效（state=stale），请重新校验");
        else { ErrorText.Text = Err(r); StatusText.Text = "保存文件失败：" + Err(r); }
    }

    private void OnEditTitle(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null || _id.Length == 0 || _doc is null) { StatusText.Text = "没有已打开的草案。"; return; }
        var title = EditTitleBox.Text.Trim();
        if (title.Length == 0) { StatusText.Text = "标题不能为空。"; return; }
        var p = _doc["params"] as JsonObject;
        var r = svc.EditParams(_id, title, S(p?["version"]), S(p?["license"]), S(p?["language"]), S(p?["description"]));
        if (r.Result is JsonObject doc) ApplyDoc(doc, "已改标题并重新渲染（→ stale）；模板草案参数可改，复制来源草案请改文件或重新复制");
        else { ErrorText.Text = Err(r); StatusText.Text = "改参数失败：" + Err(r); }
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null || _id.Length == 0) { StatusText.Text = "请先生成或重开一个草案。"; return; }
        StatusText.Text = "正在运行内置校验…";
        var r = svc.Validate(_id);
        if (r.Result is JsonObject doc)
        {
            ApplyDoc(doc, "校验完成");
            var v = doc["validation"] as JsonObject;
            var ok = v is not null && (Truth(v["ok"]));
            StatusText.Text = ok ? "校验通过（validated）：ok=true，可勾选确认后安装。" : "校验未通过（invalid）：ok=false，issues 已列出 path 与修复指引；修正后须重新校验。";
        }
        else { ErrorText.Text = Err(r); StatusText.Text = "校验调用失败：" + Err(r); }
    }

    private void OnInstall(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null || _id.Length == 0) { StatusText.Text = "请先生成或重开一个草案。"; return; }
        if (InstallConfirmCheck.IsChecked != true)
        {
            StatusText.Text = "安装被拒：请先勾选「我确认…」再点安装（无确认零副作用）。";
            return;
        }
        StatusText.Text = "正在安装：校验文件并写入，失败会回滚，不覆盖已有内容…";
        var r = svc.Install(_id, InstallConfirmCheck.IsChecked == true);
        if (r.Result is JsonObject doc)
        {
            ApplyDoc(doc, "安装成功：已写入本地域包库（原 community 源包未改）");
            var ins = doc["install"] as JsonObject;
            StatusText.Text = "已安装：" + S(ins?["path"]) + " · tree_digest=" + S(ins?["tree_digest"]) +
                " · 本地仓库视图：" + S(ins?["local_repo"]) + "（V6-14 工作台 --repo 该路径可选本包；V6-15 报告/V6-16 锁见 §13）";
            _ = LoadDraftsAsync();
        }
        else { ErrorText.Text = Err(r); StatusText.Text = "安装失败（不覆盖/已回滚）：" + Err(r); }
    }

    private void OnRepo(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = "域包向导服务未就绪"; return; }
        var r = svc.Repo();
        if (r.Result is JsonObject doc)
            RepoText.Text = "本地仓库视图：" + S(doc["path"]) + "（" + S(doc["packs"]) + " 包）· 用法：" + S(doc["workbench_hint"]);
        else { ErrorText.Text = Err(r); StatusText.Text = "本地仓库视图失败：" + Err(r); }
    }
}
