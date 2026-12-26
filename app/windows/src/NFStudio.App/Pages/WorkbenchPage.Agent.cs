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
    private void OnAgentPlan(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"); return; }
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentGoalRequired"); return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (text.Length == 0) text = BlockText.Text;
        var profile = AgentPolicyStore.Resolve(_policy).EffectiveProfile;
        var mode = profile == AgentProfile.Safe ? "suggest" : "co_pilot";
        if (_agentSteps.Count > 0)
        {
            var custom = WorkbenchJsonBoundary.CustomAgentPlan(goal, mode, SelectedDocId ?? "", _agentSteps, "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"));
            var customCheck = _svc.Agent.Require().CheckPlanObject(WorkbenchJsonBoundary.AgentPlanObject(custom));
            if (!customCheck.Ok) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanCheckFailedPrefix") + customCheck.Error?.Code + " " + customCheck.Error?.Message; return; }
            _agentPlan = custom;
            AgentPlanList.Items.Clear();
            foreach (var step in _agentSteps)
                AgentPlanList.Items.Add((step.Id ?? "?") + " · " + (step.Tool ?? "?") + " · " + (step.Risk ?? "?"));
            AgentRunButton.IsEnabled = true;
            AgentStepButton.IsEnabled = true;
            AgentCancelButton.IsEnabled = true;
            AgentResumeButton.IsEnabled = false;
            AgentRetryButton.IsEnabled = true;
            _agentCursor = 0;
            _agentCancelled = false;
            SaveAgentRun();
            AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentPlanCheckedWriteFormat", _agentSteps.Count);
            return;
        }
        var plan = WorkbenchJsonBoundary.BuiltinAgentPlan(goal, mode, SelectedDocId ?? "", DocTitleText.Text, text, "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"));
        var check = _svc.Agent.Require().CheckPlanObject(WorkbenchJsonBoundary.AgentPlanObject(plan));
        if (!check.Ok)
        {
            AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanCheckFailedPrefix") + check.Error?.Code + " " + check.Error?.Message;
            return;
        }
        _agentPlan = plan;
        AgentPlanList.Items.Clear();
        AgentPlanList.Items.Add("s001 · fulltext-search · R0 · read");
        AgentRunButton.IsEnabled = true;
        AgentStepButton.IsEnabled = true;
        AgentCancelButton.IsEnabled = true;
        AgentResumeButton.IsEnabled = false;
        AgentRetryButton.IsEnabled = true;
        _agentCursor = 0;
        _agentCancelled = false;
        SaveAgentRun();
        AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanCheckedReadOnly");
    }

    private void OnAgentExport(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"); return; }
        if (string.IsNullOrWhiteSpace(ResultBox.Text)) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNeedResult"); return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "agent-exports", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var plan = WorkbenchJsonBoundary.ExportAgentPlan(ResultBox.Text, outDir);
        var response = _svc.Agent.Require().ExecutePlanObject(WorkbenchJsonBoundary.AgentPlanObject(plan), AgentPolicyStore.ToGrant(_policy));
        AgentStatus.Text = response.Ok
            ? UxText.Get("UxCode_Workbench_AgentExportPrefix") + (WorkbenchViewParser.Verdict(response) ?? "?") + " · " + outDir
            : UxText.Get("UxCode_Workbench_AgentExportFailedPrefix") + response.Error?.Code + " " + response.Error?.Message;
    }

    private void OnAgentReport(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"); return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (string.IsNullOrWhiteSpace(text)) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNoReportText"); return; }
        var resolved = AgentPolicyStore.Resolve(_policy);
        var outDir = resolved.ReadOnly ? null : Path.Combine(HomePaths.DataHome(), "agent-reports", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        var title = string.IsNullOrWhiteSpace(DocTitleText.Text) || DocTitleText.Text == UxText.Get("UxCode_Workbench_NoDocTitlePlaceholder") ? "Agent report" : DocTitleText.Text;
        var response = _svc.Production.Require().AgentReport(title, text, AgentPolicyStore.ToJson(_policy), WorkbenchJsonBoundary.ModuleObject(_module), outDir);
        if (!response.Ok)
        {
            AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentReportFailedPrefix") + response.Error?.Code + " " + response.Error?.Message;
            return;
        }
        var report = WorkbenchViewParser.AgentReport(response);
        ResultBox.Text = report.Markdown;
        PlanList.Items.Clear();
        foreach (var step in report.PlanSteps)
            PlanList.Items.Add((step.Id ?? "?") + " · " + (step.Executor ?? "?"));
        AgentStatus.Text = outDir is null
            ? UxText.Get("UxCode_Workbench_AgentReportGeneratedReadOnly")
            : UxText.Get("UxCode_Workbench_AgentReportGeneratedExportedPrefix") + outDir;
    }

    private void OnAgentAutoPlan(object sender, RoutedEventArgs e)
    {
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentGoalRequired"); return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        OnAgentClearSteps(this, new RoutedEventArgs());
        foreach (var step in WorkbenchJsonBoundary.AutoAgentSteps(goal, SelectedDocId ?? "workbench", DocTitleText.Text, text))
            _agentSteps.Add(step);
        AgentStepList.Items.Clear();
        foreach (var step in _agentSteps)
            AgentStepList.Items.Add(step.Id + " · " + step.Tool);
        OnAgentPlan(this, new RoutedEventArgs());
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentAutoPlanPrefixFormat", _agentSteps.Count) + AgentStatus.Text;
    }

    private void OnAgentAddStep(object sender, RoutedEventArgs e)
    {
        var tool = (AgentToolBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "fulltext-search";
        string argsJson;
        var raw = AgentArgsBox.Text.Trim();
        try { argsJson = WorkbenchJsonBoundary.NormalizeAgentArgs(raw); }
        catch (Exception ex) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentArgsNotJsonPrefix") + ex.Message; return; }
        var write = tool is "assemble" or "export";
        var step = WorkbenchJsonBoundary.CreateAgentStep("s" + (_agentSteps.Count + 1).ToString("000"), tool, argsJson, write);
        _agentSteps.Add(step);
        AgentStepList.Items.Add(step.Id + " · " + tool + " · " + (write ? "write" : "read") + " · " + (write ? "R1" : "R0"));
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentStepAddedFormat", tool);
    }

    private void OnAgentRemoveStep(object sender, RoutedEventArgs e)
    {
        if (_agentSteps.Count == 0) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNoSteps"); return; }
        _agentSteps.RemoveAt(_agentSteps.Count - 1);
        AgentStepList.Items.RemoveAt(AgentStepList.Items.Count - 1);
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentStepRemovedFormat", _agentSteps.Count);
    }

    private void OnAgentClearSteps(object sender, RoutedEventArgs e)
    {
        _agentSteps.Clear();
        AgentStepList.Items.Clear();
        AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentStepsCleared");
    }

    private void OnAgentStep(object sender, RoutedEventArgs e)
    {
        if (_agentPlan is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanNotGenerated"); return; }
        if (_agentCancelled) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanCancelledRegenerate"); return; }
        var plan = _agentPlan;
        if (!plan.HasStepsArray || _agentCursor >= plan.StepCount)
        {
            AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentAllStepsDone");
            AgentStepButton.IsEnabled = false;
            return;
        }
        var step = plan.Steps[_agentCursor];
        if (step is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentStepMalformed"); return; }
        var one = WorkbenchJsonBoundary.SingleAgentStep(plan, _agentCursor);
        var response = _svc.Agent.Require().ExecutePlanObject(one, AgentPolicyStore.ToGrant(_policy));
        var verdict = response.Ok ? (WorkbenchViewParser.Verdict(response) ?? "?") : "error";
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentStepProgressFormat", _agentCursor + 1, plan.StepCount, step.Tool, verdict);
        if (!response.Ok || verdict != "pass")
        {
            _agentCancelled = true;
            AgentStepButton.IsEnabled = AgentRunButton.IsEnabled = false;
            AgentResumeButton.IsEnabled = true;
            AgentStatus.Text += " · " + UxText.Get("UxCode_Studio_StepPaused");
            SaveAgentRun();
            return;
        }
        _agentCursor++;
        SaveAgentRun();
        if (_agentCursor >= plan.StepCount) AgentStepButton.IsEnabled = false;
    }

    private void OnAgentCancel(object sender, RoutedEventArgs e)
    {
        _agentCancelled = true;
        AgentStepButton.IsEnabled = false;
        AgentRunButton.IsEnabled = false;
        AgentCancelButton.IsEnabled = false;
        AgentResumeButton.IsEnabled = _agentPlan is not null;
        SaveAgentRun();
        AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentCancelledKeepDone");
    }

    private void OnAgentLoadRun(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!File.Exists(AgentRunPath)) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNoSavedRun"); return; }
            var run = WorkbenchJsonBoundary.ParseAgentRun(File.ReadAllText(AgentRunPath));
            if (run is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentRunCorrupt"); return; }
            var plan = run.Plan;
            _agentPlan = plan;
            _agentCursor = run.Cursor;
            _agentCancelled = run.Cancelled;
            AgentPlanList.Items.Clear();
            if (plan.HasStepsArray)
                foreach (var step in plan.Steps)
                    if (step is not null)
                        AgentPlanList.Items.Add((step.Id ?? "?") + " · " + (step.Tool ?? "?"));
            AgentRunButton.IsEnabled = true;
            AgentStepButton.IsEnabled = plan.HasStepsArray && !_agentCancelled && _agentCursor < plan.StepCount;
            AgentCancelButton.IsEnabled = !_agentCancelled;
            AgentResumeButton.IsEnabled = _agentCancelled;
            AgentStatus.Text = _agentCancelled ? UxText.Format("UxCode_Workbench_AgentResumedCancelledFormat", _agentCursor) : UxText.Format("UxCode_Workbench_AgentResumedContinueFormat", _agentCursor);
        }
        catch (Exception ex) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentResumeFailedPrefix") + ex.Message; }
    }

    private void SaveAgentRun()
    {
        if (_agentPlan is null) return;
        try
        {
            var dir = Path.GetDirectoryName(AgentRunPath).Require();
            Directory.CreateDirectory(dir);
            AtomicFile.WriteAllText(AgentRunPath, WorkbenchJsonBoundary.AgentRunJson(_agentPlan, _agentCursor, _agentCancelled, DateTimeOffset.UtcNow.ToString("O")));
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    private void OnAgentResume(object sender, RoutedEventArgs e)
    {
        if (_agentPlan is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanNotGenerated"); return; }
        _agentCancelled = false;
        AgentStepButton.IsEnabled = _agentPlan.HasStepsArray && _agentCursor < _agentPlan.StepCount;
        AgentRunButton.IsEnabled = true;
        AgentCancelButton.IsEnabled = true;
        AgentResumeButton.IsEnabled = false;
        SaveAgentRun();
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentContinueNextFormat", _agentCursor + 1);
    }

    private void OnAgentExecute(object sender, RoutedEventArgs e)
    {
        _agentCancelled = false;
        if (_agentPlan is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanNotGenerated"); return; }
        var response = _svc.Agent.Require().ExecutePlanObject(WorkbenchJsonBoundary.AgentPlanObject(_agentPlan), AgentPolicyStore.ToGrant(_policy));
        if (!response.Ok)
        {
            AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentExecuteFailedPrefix") + response.Error?.Code + " " + response.Error?.Message;
            return;
        }
        var executed = WorkbenchViewParser.AgentExecute(response);
        var verdict = executed.Verdict;
        if (verdict == "pass" && _agentPlan.HasStepsArray) _agentCursor = _agentPlan.StepCount;
        else _agentCancelled = true;
        SaveAgentRun();
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentExecutedFormat", verdict, executed.EventCount ?? 0);
        AgentPlanList.Items.Clear();
        if (executed.EventCount is not null)
            foreach (var ev in executed.Events)
                AgentPlanList.Items.Add((ev.StepId ?? "?") + " · " + (ev.Status ?? "?") + " · " + (ev.Tool ?? "?"));
    }

    private void FillAdeNodes(WorkbenchGraphView graph)
    {
        _adeNodes.Clear();
        _adeChildren.Clear();
        _adeScope = null;
        AdeGraphList.Items.Clear();
        _adeGraphDigest = graph.Digest;
        if (!graph.HasNodesArray) return;
        var projection = AdeGraphProjector.Project(graph);
        _adeNodes.AddRange(projection.Nodes);
        foreach (var pair in projection.Children) _adeChildren[pair.Key] = pair.Value;
        ApplyAdeFilter();
    }

    private void OnGranularityChanged(object sender, SelectionChangedEventArgs e) => ApplyAdeFilter(announce: true);

    /// <summary>统一视图的粒度过滤：同一份图按对象类型收窄；计数写在状态栏。</summary>
    private void ApplyAdeFilter(bool announce = false)
    {
        // XAML 解析期 GranularityBox.SelectedIndex 会先于 AdeGraphList 触发一次。
        if (AdeGraphList is null || GranularityBox is null) return;
        _adeView.Clear();
        AdeGraphList.Items.Clear();
        var filter = (GranularityBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? UxText.Get("UxCode_Workbench_AgentFilterAll");
        HashSet<string>? allowed = null;
        if (_adeScope is not null)
            allowed = AdeGraphView.ScopeClosure(_adeChildren, _adeScope);
        foreach (var node in _adeNodes)
        {
            if (allowed is not null && !allowed.Contains(node.NodeId)) continue;
            var match = filter == UxText.Get("UxCode_Workbench_AgentFilterAll") ? true
                : filter == "evidence" ? node.Type is "annotation" or "claim"
                : string.Equals(node.Type, filter, StringComparison.OrdinalIgnoreCase);
            if (!match) continue;
            _adeView.Add(node);
            AdeGraphList.Items.Add(new string(' ', Math.Min(node.Depth, 6) * 2) + node.Type + " · " + node.Label);
        }
        var firstBlock = _adeView.FindIndex(n => n.Type == "block");
        if (firstBlock >= 0) AdeGraphList.SelectedIndex = firstBlock;
        else if (_adeView.Count > 0) AdeGraphList.SelectedIndex = 0;
        if (announce) AdeStatus.Text = UxText.Format("UxCode_Workbench_AgentAdeFilterSummaryFormat", _adeView.Count, _adeNodes.Count, filter);
    }

    private async void OnAttachArtifact(object sender, RoutedEventArgs e)
    {
        try
        {
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            foreach (var ext in new[] { ".txt", ".md", ".json", ".csv", ".yaml", ".yml", ".py", ".js", ".ts", ".cs", ".rs", ".html" })
                picker.FileTypeFilter.Add(ext);
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            try
            {
                var dir = Path.Combine(HomePaths.DataHome(), "artifacts");
                Directory.CreateDirectory(dir);
                var target = Path.Combine(dir, Path.GetFileName(file.Path));
                File.Copy(file.Path, target, overwrite: true);
                var extArtifact = Path.GetExtension(target).ToLowerInvariant();
                var type = extArtifact is ".py" or ".js" or ".ts" or ".cs" or ".rs" ? "code"
                    : extArtifact is ".csv" or ".json" ? "dataset" : "artifact";
                var digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(target))).ToLowerInvariant();
                var id = "file-" + digest[..12];
                _artifacts.RemoveAll(a => a.Id == id);
                _artifacts.Add(new WorkbenchArtifact(id, type, Path.GetFileName(target), digest, target));
                RefreshFormalModule();
                AdeStatus.Text = UxText.Format("UxCode_Workbench_AgentAttachedFormat", type, target);
            }
            catch (Exception ex)
            {
                AdeStatus.Text = UxText.Get("UxCode_Workbench_AgentAttachFailedPrefix") + ex.Message;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnAttachArtifact"); }
    }

    private void OnCcosTask(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"); return; }
        var doc = SelectedDocId;
        if (doc is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_SelectDocumentFirst"); return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "ccos", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var block = SelectedBlockId;
        var response = _svc.IadeWorkspace.Require().CreateCcosTask(doc, outDir, block is null ? null : new[] { block });
        AgentStatus.Text = response.Ok
            ? UxText.Get("UxCode_Workbench_AgentCcosTaskPrefix") + (WorkbenchViewParser.Path(response) ?? outDir)
            : UxText.Get("UxCode_Workbench_AgentCcosDispatchFailedPrefix") + response.Error?.Code + " " + response.Error?.Message;
    }

    private async void OnCcosImport(object sender, RoutedEventArgs e)
    {
        try
        {
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ImportCcosResult(file.Path);
            AgentStatus.Text = response.Ok
                ? UxText.Format("UxCode_Workbench_AgentCcosImportedFormat", WorkbenchViewParser.ImportedCount(response) ?? 0)
                : UxText.Get("UxCode_Workbench_AgentCcosImportFailedPrefix") + response.Error?.Code + " " + response.Error?.Message;
            if (response.Ok) OnDocSelected(this, null!);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnCcosImport"); }
    }

    private void OnAdeNodeSelected(object sender, SelectionChangedEventArgs e)
    {
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) return;
        var node = _adeView[AdeGraphList.SelectedIndex];
        AdeStatus.Text = node.Type + " · " + node.Ref + " · " + node.Digest[..Math.Min(12, node.Digest.Length)];
        if (node.Type is "artifact" or "code" or "dataset" or "table")
        {
            try
            {
                var path = Path.GetFullPath(node.Ref);
                var root = Path.GetFullPath(HomePaths.DataHome());
                if (NFStudio.App.Core.DataRootPath.IsInside(root, path) && File.Exists(path))
                {
                    BlockText.Text = File.ReadAllText(path);
                    BlockMetaText.Text = node.Type + ": " + path;
                    SetCodeMode(node.Type == "code" || node.Ref.EndsWith(".json", StringComparison.OrdinalIgnoreCase) || node.Ref.EndsWith(".py", StringComparison.OrdinalIgnoreCase) || node.Ref.EndsWith(".cs", StringComparison.OrdinalIgnoreCase), node.Ref);
                    AdeStatus.Text += UxText.Get("UxCode_Workbench_AgentLoadedIntoEditor");
                }
            }
            catch (Exception ex)
            {
                AdeStatus.Text += UxText.Get("UxCode_Workbench_AgentLoadIntoEditorFailedPrefix") + ex.Message;
            }
        }
        else
        {
            SetCodeMode(false, "");
        }
    }

}
