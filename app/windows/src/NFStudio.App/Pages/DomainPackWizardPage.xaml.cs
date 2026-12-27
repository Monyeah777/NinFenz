using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.DomainPackWizard;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-17 域包制作向导 Studio 页面：表单（域/类别/标题/前缀/计数）→ 只读查重建议 → 生成完整草案
/// （protocol/modules/pipelines/assets/samples/README）或从现有包复制 → 预览（编号/模板 digest/provenance/文件）
/// → 编辑（改后旧校验失效 stale）→ 实跑既有校验器（issues path/fix 文字）→ 勾选确认 → 本地安装。
/// 状态一律文字+数字（不只靠颜色），控件均带 AutomationProperties.Name，可纯键盘操作；读屏可读。
/// A-02：读/展示路径全部经 Domain/DomainPackWizard 的 typed view/parser/VM；页面不碰 JSON 节点。
/// UI smoke / WinUI 构建 / 读屏实跑未跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class DomainPackWizardPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private DomainPackDraftView? _doc;
    private string _id = "";
    private readonly List<string> _ids = new();
    private readonly List<DomainPackFileView> _files = new();

    public DomainPackWizardPage()
    {
        InitializeComponent();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Get("UxCode_DomainPackWizard_DataRootPrefix") + (_svc.DomainPackWizards?.Root ?? UxText.Get("UxCode_DomainPackWizard_NotReadyParen")) +
            UxText.Get("UxCode_DomainPackWizard_RootStorageHint") +
            UxText.Get("UxCode_DomainPackWizard_RootCommunityReadOnly");
        if (_svc.DomainPackWizards is null)
            StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ServiceNotReadyColon") + (_svc.Error ?? UxText.Get("UxCode_DomainPackWizard_TryAgainLater"));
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
        var vm = new DomainPackWizardPageViewModel(svc);
        var lease = PageOps.Begin();
        ShowDraftsLoading();
        try
        {
            // A-05: Python CLI 放到后台线程；离开页面时 PageOps 取消 token，CLI 进程被杀，迟到结果不写 UI。
            await PageOps.RunAsync(lease, ct => BackgroundWork.Run(() => svc.List(ct), ct), r =>
            {
                var call = vm.ParseList(r);
                if (call.Value is not { } doc)
                {
                    ErrorText.Text = Err(call.Response);
                    ShowDraftsFailed(Err(call.Response));
                    return;
                }
                DraftsList.Items.Clear();
                _ids.Clear();
                foreach (var row in doc.Drafts)
                {
                    _ids.Add(row.Id);
                    var digest = row.DraftDigest;
                    DraftsList.Items.Add(row.Id + " · state=" + row.State + " · " + row.PackId +
                        " · digest=" + digest[..Math.Min(12, digest.Length)] +
                        " · installed=" + row.Installed);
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
        StatusText.Text = UxText.Get("UxCode_DomainPackWizard_RefreshingDrafts");
    }

    private void OnDraftSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = DraftsList.SelectedIndex;
        if (i < 0 || i >= _ids.Count) return;
        var svc = _svc.DomainPackWizards;
        if (svc is null) return;
        ClearError();
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.Show(_ids[i]);
        if (call.Value is { } doc) ApplyDoc(doc, UxText.Get("UxCode_DomainPackWizard_ReopenedDraftPrefix") + _ids[i]);
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ReopenFailedPrefix") + Err(call.Response); }
    }

    private void ApplyDoc(DomainPackDraftView doc, string prefix)
    {
        _doc = doc;
        _id = doc.Id;
        _files.Clear();
        FilesList.Items.Clear();
        var state = doc.State;
        var basis = doc.Basis;
        var tpl = basis?.Template;
        var alloc = doc.Allocation;
        var derived = doc.DerivedFrom;
        var val = doc.Validation;
        DraftIdText.Text = UxText.Get("UxCode_DomainPackWizard_DraftIdPrefix") + _id;
        StateText.Text = "state=" + state + UxText.Get("UxCode_DomainPackWizard_StateLegend");
        DigestText.Text = "draft_digest=" + doc.DraftDigest + " · validated_digest=" +
            (val is null ? UxText.Get("UxCode_DomainPackWizard_NotValidatedParen") : (val.ValidatedDigest.Length > 0 ? val.ValidatedDigest : UxText.Get("UxCode_DomainPackWizard_NoneFailedParen")));
        TemplateText.Text = UxText.Get("UxCode_DomainPackWizard_TemplatePrefix") + (tpl?.Id ?? "") + "@" + (tpl?.Version ?? "") + " · digest=" + (tpl?.Digest ?? "");
        AllocationText.Text = UxText.Get("UxCode_DomainPackWizard_AllocationModulesPrefix") + (alloc?.ModuleIds ?? "") + UxText.Get("UxCode_DomainPackWizard_SepPipelines") + (alloc?.PipelineIds ?? "") +
            UxText.Get("UxCode_DomainPackWizard_SepAssetKeys") + (alloc?.AssetKeys ?? "") + UxText.Get("UxCode_DomainPackWizard_SepSamples") + (alloc?.SampleIds ?? "");
        ProvenanceText.Text = UxText.Get("UxCode_DomainPackWizard_ProvenanceParamsDigestPrefix") + (derived?.ParamsDigest ?? "") + " · copied_from=" +
            (basis?.CopiedFromText is { Length: > 2 } cf ? cf : "null") + " · tree_digest=" +
            (basis?.CopiedFromTreeDigest ?? "");
        foreach (var fo in doc.Files)
        {
            _files.Add(fo);
            var dg = fo.Digest;
            FilesList.Items.Add(fo.Kind + " · " + fo.Path + " · " + dg[..Math.Min(12, dg.Length)]);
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
            var parts = new List<string>();
            foreach (var c in val.Checks) parts.Add(c.Name + "=" + (c.Ok ? "ok" : "FAIL"));
            CheckSummaryText.Text = UxText.Get("UxCode_DomainPackWizard_ValidationPrefix") + (val.Ok ? UxText.Get("UxCode_DomainPackWizard_Passed") : UxText.Get("UxCode_DomainPackWizard_Failed")) +
                " · issues=" + val.IssuesCount + " · " + string.Join(" · ", parts);
            foreach (var io in val.Issues)
            {
                IssuesList.Items.Add("[" + io.Source + "] " + io.Code + " @ " + io.Path +
                    " · " + io.Message + UxText.Get("UxCode_DomainPackWizard_SepFixGuidance") + io.Fix);
            }
        }
        else CheckSummaryText.Text = UxText.Get("UxCode_DomainPackWizard_NotValidatedYetHint");
        var inst = doc.Install;
        if (inst is not null)
        {
            InstalledText.Text = UxText.Get("UxCode_DomainPackWizard_InstalledToLocalPrefix") + inst.Path + " · tree_digest=" + inst.TreeDigest +
                " · local_repo=" + inst.LocalRepo;
            RepoText.Text = UxText.Get("UxCode_DomainPackWizard_LocalRepoViewPrefix") + inst.LocalRepo +
                UxText.Get("UxCode_DomainPackWizard_OptionalWorkbenchCmd") + inst.LocalRepo;
        }
        StatusText.Text = prefix + UxText.Get("UxCode_DomainPackWizard_StateColonSuffix") + state + UxText.Get("UxCode_DomainPackWizard_FullwidthSemicolon") + (state == "validated" ? UxText.Get("UxCode_DomainPackWizard_CanCheckConfirmToInstall") : state == "invalid" ? UxText.Get("UxCode_DomainPackWizard_FixPerIssuesRevalidate") : state == "stale" ? UxText.Get("UxCode_DomainPackWizard_ModifiedOldValidationStale") : state == "installed" ? UxText.Get("UxCode_DomainPackWizard_InstalledNoEditOrReinstall") : UxText.Get("UxCode_DomainPackWizard_ClickRunValidation"));
    }

    private bool ReadInt(TextBox box, string label, out int value)
    {
        if (!int.TryParse(box.Text.Trim(), out value))
        {
            ErrorText.Text = UxText.Get("UxCode_DomainPackWizard_InvalidParamPrefix") + label + UxText.Get("UxCode_DomainPackWizard_MustBeIntegerCurrentPrefix") + box.Text + UxText.Get("UxCode_DomainPackWizard_MustBeIntegerFixSuffix");
            StatusText.Text = UxText.Get("UxCode_DomainPackWizard_FormValidationFailedPrefix") + label + UxText.Get("UxCode_DomainPackWizard_NotIntegerCoreNotCalled");
            return false;
        }
        return true;
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ServiceNotReady"); return; }
        if (!ReadInt(ModuleCountBox, UxText.Get("UxCode_DomainPackWizard_ModuleCount"), out var mc) || !ReadInt(PipelineCountBox, UxText.Get("UxCode_DomainPackWizard_PipelineCount"), out var pc) ||
            !ReadInt(AssetCountBox, UxText.Get("UxCode_DomainPackWizard_AssetCount"), out var ac) || !ReadInt(SampleCountBox, UxText.Get("UxCode_DomainPackWizard_SampleCount"), out var sc)) return;
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.Check(DomainBox.Text.Trim(), CategoryBox.Text.Trim(), PackIdBox.Text.Trim(), ModulePrefixBox.Text.Trim(),
            VersionBox.Text.Trim(), LicenseBox.Text.Trim(), LanguageBox.Text.Trim(), DescriptionBox.Text.Trim(), mc, pc, ac, sc);
        if (call.Value is not { } doc) { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_CheckRequestFailedPrefix") + Err(call.Response); return; }
        if (doc.Ok)
        {
            var a = doc.Allocation;
            CheckResultText.Text = UxText.Get("UxCode_DomainPackWizard_CheckOkPrefix") + (a?.PackId ?? "") + " · category=" + (a?.Category ?? "") +
                " · modules=" + (a?.ModuleIds ?? "") + " · pipelines=" + (a?.PipelineIds ?? "") + " · assets=" + (a?.AssetKeys ?? "") +
                UxText.Get("UxCode_DomainPackWizard_AvailablePipelineCandidatesPrefix") + (doc.Suggestions?.PipelineIds ?? "");
            StatusText.Text = UxText.Get("UxCode_DomainPackWizard_CheckOkStatus");
        }
        else
        {
            var sb = new System.Text.StringBuilder();
            sb.Append(UxText.Get("UxCode_DomainPackWizard_CheckFailedPrefix")).Append(doc.Message).Append(UxText.Get("UxCode_DomainPackWizard_SepFixGuidance")).Append(doc.Fix);
            foreach (var c in doc.Conflicts)
                sb.Append(UxText.Get("UxCode_DomainPackWizard_ConflictSep")).Append(c.Namespace).Append(':').Append(c.Value)
                    .Append(UxText.Get("UxCode_DomainPackWizard_OwnedByOpenParen")).Append(c.Owner).Append(UxText.Get("UxCode_DomainPackWizard_CloseParenArrow")).Append(c.Fix);
            var sg = doc.Suggestions;
            if (sg is not null) sb.Append(UxText.Get("UxCode_DomainPackWizard_AvailableCandidatesPrefix")).Append(sg.PipelineIds)
                .Append(" · pack_ids=").Append(sg.PackIds).Append(" · categories=").Append(sg.Categories);
            CheckResultText.Text = sb.ToString();
            StatusText.Text = UxText.Get("UxCode_DomainPackWizard_IdConflictStatus");
        }
    }

    private void OnTemplates(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ServiceNotReady"); return; }
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.Templates();
        if (call.Value is { } doc)
            TemplatesText.Text = UxText.Get("UxCode_DomainPackWizard_BuiltinTemplatePrefix") + doc.Id + "@" + doc.Version + " · digest=" + doc.Digest +
                " · renderer=" + doc.Renderer + " · files=" + doc.FilesCount + UxText.Get("UxCode_DomainPackWizard_TemplateTypesPlaceholdersPrefix") + doc.Placeholders;
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ReadTemplateFailedPrefix") + Err(call.Response); }
    }

    private void OnNew(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ServiceNotReady"); return; }
        if (!ReadInt(ModuleCountBox, UxText.Get("UxCode_DomainPackWizard_ModuleCount"), out var mc) || !ReadInt(PipelineCountBox, UxText.Get("UxCode_DomainPackWizard_PipelineCount"), out var pc) ||
            !ReadInt(AssetCountBox, UxText.Get("UxCode_DomainPackWizard_AssetCount"), out var ac) || !ReadInt(SampleCountBox, UxText.Get("UxCode_DomainPackWizard_SampleCount"), out var sc)) return;
        StatusText.Text = UxText.Get("UxCode_DomainPackWizard_GeneratingDraftStatus");
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.New(DomainBox.Text.Trim(), CategoryBox.Text.Trim(), PackIdBox.Text.Trim(), TitleBox.Text.Trim(),
            ModulePrefixBox.Text.Trim(), VersionBox.Text.Trim(), LicenseBox.Text.Trim(), LanguageBox.Text.Trim(),
            DescriptionBox.Text.Trim(), mc, pc, ac, sc);
        if (call.Value is { } doc) { ApplyDoc(doc, UxText.Get("UxCode_DomainPackWizard_DraftGeneratedPrefix")); _ = LoadDraftsAsync(); }
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_GenerationRejectedPrefix") + Err(call.Response); }
    }

    private void OnCopy(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ServiceNotReady"); return; }
        if (SourcePackBox.Text.Trim().Length == 0) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_SourcePackRequired"); return; }
        StatusText.Text = UxText.Get("UxCode_DomainPackWizard_CopyingStatus");
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.Copy(SourcePackBox.Text, CopyPackIdBox.Text.Trim(), CopyCategoryBox.Text.Trim(), CopyTitleBox.Text.Trim(),
            VersionBox.Text.Trim(), LicenseBox.Text.Trim(), LanguageBox.Text.Trim(), DescriptionBox.Text.Trim());
        if (call.Value is { } doc) { ApplyDoc(doc, UxText.Get("UxCode_DomainPackWizard_CopiedNewIdPrefix")); _ = LoadDraftsAsync(); }
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_CopyFailedPrefix") + Err(call.Response); }
    }

    private void OnFileSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = FilesList.SelectedIndex;
        if (i < 0 || i >= _files.Count) return;
        FilePathBox.Text = _files[i].Path;
        FileContentBox.Text = _files[i].Content;
        StatusText.Text = UxText.Get("UxCode_DomainPackWizard_FileLoadedPrefix") + FilePathBox.Text + UxText.Get("UxCode_DomainPackWizard_OpenParenKind") + _files[i].Kind + UxText.Get("UxCode_DomainPackWizard_LoadedIntoEditorSuffix");
    }

    private void OnEditFile(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null || _id.Length == 0) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_NoOpenDraft"); return; }
        if (FilePathBox.Text.Trim().Length == 0) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_SelectOrEnterPath"); return; }
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.EditFile(_id, FilePathBox.Text, FileContentBox.Text ?? "");
        if (call.Value is { } doc) ApplyDoc(doc, UxText.Get("UxCode_DomainPackWizard_FileSavedStalePrefix"));
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_SaveFileFailedPrefix") + Err(call.Response); }
    }

    private void OnEditTitle(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null || _id.Length == 0 || _doc is null) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_NoOpenDraft"); return; }
        var title = EditTitleBox.Text.Trim();
        if (title.Length == 0) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_TitleRequired"); return; }
        var p = _doc.Params;
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.EditParams(_id, title, p?.Version ?? "", p?.License ?? "", p?.Language ?? "", p?.Description ?? "");
        if (call.Value is { } doc) ApplyDoc(doc, UxText.Get("UxCode_DomainPackWizard_TitleChangedRerenderedPrefix"));
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_EditParamsFailedPrefix") + Err(call.Response); }
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null || _id.Length == 0) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_GenerateOrReopenFirst"); return; }
        StatusText.Text = UxText.Get("UxCode_DomainPackWizard_RunningValidationStatus");
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.Validate(_id);
        if (call.Value is { } doc)
        {
            ApplyDoc(doc, UxText.Get("UxCode_DomainPackWizard_ValidationCompletePrefix"));
            var v = doc.Validation;
            var ok = v is not null && v.Ok;
            StatusText.Text = ok ? UxText.Get("UxCode_DomainPackWizard_ValidationPassedStatus") : UxText.Get("UxCode_DomainPackWizard_ValidationFailedStatus");
        }
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ValidationCallFailedPrefix") + Err(call.Response); }
    }

    private void OnInstall(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null || _id.Length == 0) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_GenerateOrReopenFirst"); return; }
        if (InstallConfirmCheck.IsChecked != true)
        {
            StatusText.Text = UxText.Get("UxCode_DomainPackWizard_InstallRejectedNoConfirm");
            return;
        }
        StatusText.Text = UxText.Get("UxCode_DomainPackWizard_InstallingStatus");
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.Install(_id, InstallConfirmCheck.IsChecked == true);
        if (call.Value is { } doc)
        {
            ApplyDoc(doc, UxText.Get("UxCode_DomainPackWizard_InstallSucceededPrefix"));
            var ins = doc.Install;
            EvidenceDrawer.Show(UxText.Get("UxCode_DomainPackWizard_InstalledPrefix") + (ins?.Path ?? "") + " · tree_digest=" + (ins?.TreeDigest ?? "") +
                UxText.Get("UxCode_DomainPackWizard_SepLocalRepoView") + (ins?.LocalRepo ?? "") + UxText.Get("UxCode_DomainPackWizard_InstalledRepoHint"));
            StatusText.Text = UxText.Get("UxCode_DomainPackWizard_InstalledPrefix") + (ins?.Path ?? "") +
                UxText.Get("UxCode_DomainPackWizard_SepLocalRepoView") + (ins?.LocalRepo ?? "") + UxText.Get("UxCode_DomainPackWizard_InstalledRepoHint");
            _ = LoadDraftsAsync();
        }
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_InstallFailedPrefix") + Err(call.Response); }
    }

    private void OnRepo(object sender, RoutedEventArgs e)
    {
        ClearError();
        var svc = _svc.DomainPackWizards;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_DomainPackWizard_ServiceNotReady"); return; }
        var vm = new DomainPackWizardPageViewModel(svc);
        var call = vm.Repo();
        if (call.Value is { } doc)
            RepoText.Text = UxText.Get("UxCode_DomainPackWizard_LocalRepoViewPrefix") + doc.Path + UxText.Get("UxCode_DomainPackWizard_OpenParenFullwidth") + doc.Packs + UxText.Get("UxCode_DomainPackWizard_PackagesUsageMiddle") + doc.WorkbenchHint;
        else { ErrorText.Text = Err(call.Response); StatusText.Text = UxText.Get("UxCode_DomainPackWizard_LocalRepoViewFailedPrefix") + Err(call.Response); }
    }
}
