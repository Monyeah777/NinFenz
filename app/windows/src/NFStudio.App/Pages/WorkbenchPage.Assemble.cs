using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;
using System.Security.Cryptography;
using System.Text;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private bool _assembleBusy;

    private async void OnAssemble(object sender, RoutedEventArgs e)
    {
        try { await RunAssembleWithFeedbackAsync(false); }
        catch (Exception ex) { App.ReportUiException(ex, "OnAssemble"); }
    }

    private async void OnAssembleAll(object sender, RoutedEventArgs e)
    {
        try { await RunAssembleWithFeedbackAsync(true); }
        catch (Exception ex) { App.ReportUiException(ex, "OnAssembleAll"); }
    }

    /// <summary>H4: show the pending state and disable both assemble actions while the synchronous build runs.</summary>
    private async Task RunAssembleWithFeedbackAsync(bool allSources)
    {
        if (_assembleBusy) return;
        _assembleBusy = true;
        var wasAssembleEnabled = AssembleButton.IsEnabled;
        var wasAllEnabled = AssembleAllButton.IsEnabled;
        AssembleButton.IsEnabled = false;
        AssembleAllButton.IsEnabled = false;
        var pending = UxText.Get("UxCode_Workbench_Assembling");
        AssembleStatus.Text = pending;
        try
        {
            await Task.Yield(); // let the pending text render before the synchronous build
            if (!RunAssemble(allSources) && AssembleStatus.Text == pending)
                AssembleStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_AssembleFailed");
        }
        finally
        {
            _assembleBusy = false;
            AssembleButton.IsEnabled = wasAssembleEnabled;
            AssembleAllButton.IsEnabled = wasAllEnabled;
        }
    }

    private bool RunAssemble(bool allSources)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return false; }
        var workbench = _svc.Workbench.Require();
        workbench.InvalidateOutput();
        ResultBox.Text = "";
        PlanList.Items.Clear();
        PlanStatus.Text = "";
        List<WorkbenchClaimView> claims;
        string text;
        try
        {
            claims = ReadAssembleClaims();
            text = ResolveAssembleText(allSources);
        }
        catch (InvalidDataException error)
        {
            AssembleStatus.Text = error.Message;
            return false;
        }
        if (string.IsNullOrWhiteSpace(text)) { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleNoText"); return false; }
        var title = WorkbenchAssembleFlow.ResolveTitle(allSources, DocTitleText.Text);
        workbench.Title = title;
        workbench.SetText(text);
        if (!workbench.Build(WorkbenchJsonBoundary.ClaimObjects(claims), WorkbenchJsonBoundary.AssembleInputsObject(_assembleInputs)))
        {
            AssembleStatus.Text = workbench.Error ?? UxText.Get("UxCode_Workbench_AssembleFailed");
            return false;
        }
        ShowAssemblePlan(workbench);
        AssembleStatus.Text = WorkbenchAssembleFlow.DescribeAssembled(workbench.Markdown.Length, workbench.LastUncited.Count);
        PersistAssembleProvenance(workbench);
        return true;
    }

    /// <summary>A-04：RunAssemble 的 claim 读取（EvidenceToggle 关时为空）。</summary>
    private List<WorkbenchClaimView> ReadAssembleClaims()
    {
        var claims = new List<WorkbenchClaimView>();
        if (!EvidenceToggle.IsOn) return claims;
        var claimResponse = _svc.IadeWorkspace.Require().ClaimList();
        if (!claimResponse.Ok) throw new InvalidDataException(ProductionWorkbench.DescribeFailure(claimResponse));
        claims.AddRange(WorkbenchViewParser.Claims(claimResponse));
        return claims;
    }

    /// <summary>A-04：RunAssemble 的正文来源——全源时逐文档打开取块，否则取当前块；空白过滤/回退在 Core。</summary>
    private string ResolveAssembleText(bool allSources)
    {
        var sourceTexts = new List<string?>();
        if (allSources)
        {
            if (_documents.Count == 0) throw new InvalidDataException(UxText.Get("UxCode_Workbench_AssembleNoText"));
            foreach (var doc in _documents)
            {
                var id = doc.Id;
                if (string.IsNullOrWhiteSpace(id)) throw new InvalidDataException(UxText.Get("UxCode_Studio_Incomplete"));
                var opened = _svc.IadeWorkspace.Require().Open(id);
                var openedView = WorkbenchViewParser.Open(opened);
                if (!opened.Ok) throw new InvalidDataException(id + " · " + ProductionWorkbench.DescribeFailure(opened));
                if (openedView is null || !openedView.Blocks.Any(b => !string.IsNullOrWhiteSpace(b.Text)))
                    throw new InvalidDataException(id + " · " + UxText.Get("UxCode_Studio_Incomplete"));
                foreach (var block in openedView.Blocks) sourceTexts.Add(block.Text);
            }
        }
        else
        {
            foreach (var block in _blocks) sourceTexts.Add(block.Id == SelectedBlockId ? BlockText.Text : block.Text);
        }
        return WorkbenchAssembleFlow.ComposeSourceText(sourceTexts, BlockText.Text);
    }

    /// <summary>A-04：把装配结果落到 ResultBox/PlanList/PlanStatus，L0 校验文案由 Core 纯函数生成。</summary>
    private void ShowAssemblePlan(ProductionWorkbench workbench)
    {
        ResultBox.Text = workbench.Markdown;
        var planView = WorkbenchJsonBoundary.PlanView(workbench.LastPlan);
        PlanList.Items.Clear();
        if (planView is not null && planView.HasStepsArray)
            foreach (var step in planView.Steps)
                PlanList.Items.Add(WorkbenchDisplay.StepLine(step));
        var planSchema = planView?.Schema ?? "?";
        var metaDigest = WorkbenchJsonBoundary.MetaDigest(workbench.LastMeta);
        if (workbench.LastPlan is not null && workbench.LastSpec is not null)
        {
            var validation = _svc.Production.Require().Validate(workbench.Markdown, workbench.LastSpec, workbench.LastPlan, "L0");
            PlanStatus.Text = WorkbenchAssembleFlow.DescribePlan(planSchema, PlanList.Items.Count,
                planView?.ModuleCount ?? 0, planView?.SlotCount ?? 0, metaDigest, validation);
        }
        else
        {
            PlanStatus.Text = WorkbenchAssembleFlow.DescribeMissingPlan(planSchema);
        }
    }

    /// <summary>A-04：资产回库 provenance 与 sidecar 落盘（仅本次有槽位输入且核心返回 plan 时）。</summary>
    private void PersistAssembleProvenance(ProductionWorkbench workbench)
    {
        if (_assembleInputs.Count == 0) return;
        var provenance = WorkbenchJsonBoundary.ProvenanceFor(_assembleInputs, _assetProvenance);
        if (provenance.Count == 0 || workbench.LastPlan is null) return;
        WorkbenchJsonBoundary.AttachAssetProvenance(workbench, provenance);
        try
        {
            AtomicFile.WriteAllText(Path.Combine(HomePaths.DataHome(), "workbench-provenance.json"),
                WorkbenchJsonBoundary.ProvenanceIndented(provenance));
            AssembleStatus.Text += " · provenance " + string.Join("; ", provenance.Labels);
        }
        catch (Exception ex)
        {
            AssembleStatus.Text += UxText.Format("UxCode_Workbench_AssembleProvenanceWriteFailedFormat", ex.GetType().Name);
        }
    }

    /// <summary>资产回库到装配链：选一个已签名资产，把正文填进指定槽位，下次装配使用。</summary>
    private async void OnAssetToSlot(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { AssembleStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"); return; }
            var assets = NFStudio.App.Core.AssetLibrary.List(HomePaths.DataHome());
            if (assets.Count == 0) { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleAssetLibraryEmpty"); return; }
            var dialogTitle = UxText.Get("UxCode_Workbench_AssembleAssetToSlotTitle");
            var list = new ListView { Height = 200 };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(list, dialogTitle);
            foreach (var entry in assets)
                list.Items.Add(entry.Name + " · " + entry.Id + " · " + entry.Digest[..Math.Min(8, entry.Digest.Length)]);
            list.SelectedIndex = 0;
            var slotBox = new TextBox { Header = UxText.Get("UxCode_Workbench_AssembleSlotIdHeader"), PlaceholderText = "SLT-01" };
            var panel = new StackPanel { Spacing = 8 };
            panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Workbench_AssembleAssetToSlotBody"), TextWrapping = TextWrapping.Wrap });
            panel.Children.Add(list);
            panel.Children.Add(slotBox);
            var dialog = new ContentDialog
            {
                Title = dialogTitle,
                Content = panel,
                PrimaryButtonText = UxText.Get("UxCode_Workbench_AssembleInsertButton"),
                CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"),
                XamlRoot = XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var index = list.SelectedIndex;
            if (index < 0 || index >= assets.Count) return;
            var slot = slotBox.Text.Trim();
            if (slot.Length == 0) { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleSlotIdRequired"); return; }
            var chosen = assets[index];
            var verified = _svc.IadeWorkspace.Require().VerifyAsset(chosen.ManifestPath);
            if (!verified.Ok) { AssembleStatus.Text = UxText.Format("UxCode_Workbench_AssembleAssetVerifyFailedFormat", verified.Error?.Message ?? UxText.Get("UxCode_Workbench_AssembleSeeResultIssues"), verified.Error?.Code); return; }
            var content = NFStudio.App.Core.AssetLibrary.ReadContent(chosen);
            if (string.IsNullOrWhiteSpace(content)) { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleAssetContentEmpty"); return; }
            _svc.Workbench.Require().InvalidateOutput();
            _assembleInputs.Set(slot, content);
            _assetProvenance[slot] = chosen.Id + " · sha256:" + chosen.Digest[..Math.Min(12, chosen.Digest.Length)];
            AssembleStatus.Text = UxText.Format("UxCode_Workbench_AssembleAssetInsertedFormat", chosen.Id, slot, content.Length);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnAssetToSlot"); }
    }

    private void OnValidateL1(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AssembleStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"); return; }
        var plan = _svc.Workbench?.LastPlan;
        var spec = _svc.Workbench?.LastSpec;
        if (plan is null || spec is null) { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleL1NeedsPlan"); return; }
        var response = _svc.Production.Require().Validate(_svc.Workbench.Require().Markdown, spec, plan, "L1");
        if (response.Ok)
        {
            var count = WorkbenchViewParser.Validation(response).ErrorCount;
            AssembleStatus.Text = UxText.Format("UxCode_Workbench_AssembleL1PassedFormat", count);
        }
        else
        {
            AssembleStatus.Text = UxText.Format("UxCode_Workbench_AssembleL1FailedFormat",
                response.Error?.Message ?? UxText.Get("UxCode_Workbench_AssembleSeeResultIssues"), response.Error?.Code ?? "N/A");
        }
    }

    private void OnRunCheckpoint(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AssembleStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"); return; }
        var plan = _svc.Workbench?.LastPlan;
        if (plan is null) { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleCheckpointNeedsPlan"); return; }
        if (WorkbenchJsonBoundary.PlanSchema(plan) != "nf-assembly-plan/2") { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleNotPlan2"); return; }
        if (ResultBox.Text.ReplaceLineEndings() != _svc.Workbench.Require().Markdown.ReplaceLineEndings())
        {
            AssembleStatus.Text = UxText.Get("UxCode_Studio_ResultMismatch");
            return;
        }
        var runDir = Path.Combine(HomePaths.DataHome(), "runs", DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff") + "-" + Guid.NewGuid().ToString("N"));
        var response = _svc.Production.Require().RunAssemble(plan, runDir);
        if (!response.Ok) { AssembleStatus.Text = UxText.Format("UxCode_Workbench_AssembleCheckpointFailedFormat", response.Error?.Message ?? "", response.Error?.Code); return; }
        _lastRunDir = runDir;
        SaveSession();
        var checkpoint = WorkbenchViewParser.Checkpoint(response);
        var status = checkpoint.Status;
        var next = checkpoint.Next;
        AssembleStatus.Text = UxText.Format("UxCode_Workbench_AssembleCheckpointStatusFormat", status, runDir) + (string.IsNullOrEmpty(next) ? "" : " · next " + next);
    }

    private bool _resuming;
    private async void OnResumeCheckpoint(object sender, RoutedEventArgs e)
    {
        if (_resuming) return;
        if (_lastRunDir is not { } directory) { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleRunCheckpointFirst"); return; }
        _resuming = true;
        try
        {
            var recompute = false;
            var plan = _svc.Workbench?.LastPlan;
            var response = _svc.Production.Require().ResumeAssemble(directory, confirmGate: false, plan: plan);
            if (!response.Ok && response.Error?.Code == "NF-ASM-011")
            {
                var staleDialog = new ContentDialog
                {
                    XamlRoot = XamlRoot,
                    Title = UxText.Get("UxCode_Workbench_StaleRecomputeTitle"),
                    Content = UxText.Get("UxCode_Workbench_StaleRecomputeBody"),
                    PrimaryButtonText = UxText.Get("UxCode_Workbench_StaleRecomputeAction"),
                    CloseButtonText = UxText.Get("UxCode_Studio_KeepPaused"),
                    DefaultButton = ContentDialogButton.Close
                };
                var staleLease = PageOps.Begin();
                if (await staleDialog.ShowAsync() != ContentDialogResult.Primary || !PageOps.IsCurrent(staleLease)) return;
                recompute = true;
                response = _svc.Production.Require().ResumeAssemble(directory, confirmGate: false, recompute: true, plan: plan);
            }
            if (!response.Ok && response.Error?.Code == "NF-ASM-009")
            {
                var review = CheckpointReview.Read(directory);
                var lease = PageOps.Begin();
                if (review is null) { AssembleStatus.Text = UxText.Get("UxCode_Studio_GateChanged"); return; }
                var dialog = new ContentDialog
                {
                    XamlRoot = XamlRoot,
                    Title = UxText.Get("UxCode_Studio_GateTitle"),
                    Content = UxText.Format("UxCode_Studio_GateBody", review.RunId, review.Step, review.PlanDigest, directory),
                    PrimaryButtonText = UxText.Get("UxCode_Studio_Approve"),
                    CloseButtonText = UxText.Get("UxCode_Studio_KeepPaused"),
                    DefaultButton = ContentDialogButton.Close
                };
                if (await dialog.ShowAsync() != ContentDialogResult.Primary || !PageOps.IsCurrent(lease)) return;
                if (!review.IsCurrent(_lastRunDir)) { AssembleStatus.Text = UxText.Get("UxCode_Studio_GateChanged"); return; }
                response = _svc.Production.Require().ResumeAssemble(directory, confirmGate: true, recompute: recompute, plan: plan);
            }
            AssembleStatus.Text = response.Ok
                ? UxText.Format("UxCode_Workbench_AssembleCheckpointResumedFormat", WorkbenchViewParser.Status(response) ?? "?", directory)
                : UxText.Format("UxCode_Workbench_AssembleResumeFailedFormat", response.Error?.Message, response.Error?.Code);
        }
        catch (Exception ex) { AssembleStatus.Text = UxText.Get("UxCode_Studio_GateChanged") + " · " + ex.Message; App.ReportUiException(ex, "OnResumeCheckpoint"); }
        finally { _resuming = false; }
    }

    private void OnRollbackCheckpoint(object sender, RoutedEventArgs e)
    {
        if (_lastRunDir is null) { AssembleStatus.Text = UxText.Get("UxCode_Workbench_AssembleRunCheckpointFirst"); return; }
        var response = _svc.Production.Require().RollbackAssemble(_lastRunDir);
        AssembleStatus.Text = response.Ok
            ? UxText.Format("UxCode_Workbench_AssembleCheckpointRolledBackFormat", WorkbenchViewParser.Status(response) ?? "?", _lastRunDir)
            : UxText.Format("UxCode_Workbench_AssembleRollbackFailedFormat", response.Error?.Code, response.Error?.Message);
    }

    private void OnExportResult(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
        var workbench = _svc.Workbench!;
        if (workbench.CurrentOutput is null) { AssembleStatus.Text = workbench.PreviousOutput is null ? UxText.Get("UxCode_Workbench_AssembleFirst") : workbench.OutputHint; return; }
        if (ResultBox.Text.ReplaceLineEndings() != workbench.Markdown.ReplaceLineEndings())
        {
            AssembleStatus.Text = UxText.Get("UxCode_Studio_ResultMismatch");
            return;
        }
        var format = (ExportFormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "md";
        var stamp = DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff") + "-" + Guid.NewGuid().ToString("N");
        var outDir = Path.Combine(HomePaths.DataHome(), "exports", stamp);
        Directory.CreateDirectory(outDir);
        if (!workbench.Export(outDir, format))
        {
            AssembleStatus.Text = workbench.Error ?? UxText.Get("UxCode_Workbench_AssembleExportFailed");
            return;
        }
        AssembleStatus.Text = UxText.Format("UxCode_Workbench_AssembleExportedFormat", format, outDir);
        _artifacts.RemoveAll(a => a.Id == "result-export");
        var resultPath = Directory.EnumerateFiles(outDir, "*", SearchOption.TopDirectoryOnly).FirstOrDefault();
        if (resultPath is not null)
        {
            var digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(resultPath))).ToLowerInvariant();
            _artifacts.Add(new WorkbenchArtifact("result-export", "artifact", Path.GetFileName(resultPath), digest, resultPath));
            RefreshFormalModule();
        }
    }

}
