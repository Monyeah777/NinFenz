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
    private AgentProgress _progress = AgentProgress.Start(AgentRunFolder, "");
    private string? _stepsContext;
    private bool _updatingHistory;
    private string _openedDocumentRevision = "";

    private bool EnsureWorkbench()
    {
        if (_svc.Ensure()) return true;
        AgentStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded");
        return false;
    }

    private bool CheckDocument()
    {
        if (SelectedDocId is null) return true;
        if (AgentProgress.DocumentCurrent(_svc.IadeWorkspace.Require(), SelectedDocId, _openedDocumentRevision)) return true;
        _agentPlan = null;
        RefreshAgentButtons();
        AgentStatus.Text = UxText.Get("UxCode_Studio_ContextChanged");
        return false;
    }

    private void HistorySelected(object sender, SelectionChangedEventArgs e)
    {
        if (_updatingHistory || AgentHistory.SelectedItem is not ComboBoxItem { Tag: string path } ||
            path == _progress.FilePath) return;
        _agentPlan = null;
        RefreshAgentButtons();
        AgentPlanList.Items.Clear();
        AgentStatus.Text = UxText.Get("UxCode_Studio_History");
    }

    private void ReflectProgress()
    {
        _updatingHistory = true;
        try
        {
            var existing = AgentHistory.Items.OfType<ComboBoxItem>().FirstOrDefault(item =>
                item.Tag as string == _progress.FilePath);
            if (existing is not null) AgentHistory.Items.Remove(existing);
            var status = _agentCursor == _agentPlan?.StepCount ? "UxCode_Studio_Done" :
                _agentCancelled ? "UxCode_Studio_Paused" : "UxCode_Studio_Ready";
            var item = new ComboBoxItem
            {
                Tag = _progress.FilePath,
                Content = $"{DateTime.Now:MM-dd HH:mm:ss} · {AgentGoalBox.Text} · {_agentCursor}/{_agentPlan?.StepCount} · {UxText.Get(status)}"
            };
            AgentHistory.Items.Insert(0, item);
            AgentHistory.SelectedIndex = 0;
        }
        finally { _updatingHistory = false; }
    }

    private string CurrentContext()
    {
        var text = string.Join(Environment.NewLine + Environment.NewLine,
            _blocks.Select(b => b.Id == SelectedBlockId ? BlockText.Text : b.Text ?? "")
                .Where(t => !string.IsNullOrWhiteSpace(t)));
        return AgentProgress.Fingerprint(SelectedDocId, DocTitleText.Text,
            string.IsNullOrWhiteSpace(text) ? BlockText.Text : text, AgentGoalBox.Text, _openedDocumentRevision);
    }

    private void RefreshHistory()
    {
        _updatingHistory = true;
        try
        {
            AgentHistory.Items.Clear();
            foreach (var file in AgentProgress.History(AgentRunFolder))
            {
                var item = new ComboBoxItem { Tag = file };
                try
                {
                    var saved = new AgentProgress(file);
                    var run = saved.Load();
                    var label = run is null ? UxText.Get("UxCode_Workbench_AgentRunCorrupt") :
                        saved.Uncertain ? UxText.Get("UxCode_Studio_CheckWrite") :
                        run.Cursor == run.Plan.StepCount ? UxText.Get("UxCode_Studio_Done") :
                        run.Cancelled ? UxText.Get("UxCode_Studio_Paused") : UxText.Get("UxCode_Studio_Ready");
                    item.Content = $"{File.GetLastWriteTime(file):MM-dd HH:mm:ss} · {saved.Goal} · {run?.Cursor}/{run?.Plan.StepCount} · {label}";
                }
                catch (Exception ex) { StartupDiag.WriteCrash(ex, "agent-history"); item.Content = UxText.Get("UxCode_Workbench_AgentRunCorrupt"); }
                AgentHistory.Items.Add(item);
                if (file == _progress.FilePath) AgentHistory.SelectedItem = item;
            }
            if (AgentHistory.SelectedIndex < 0 && AgentHistory.Items.Count > 0) AgentHistory.SelectedIndex = 0;
        }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "agent-history"); AgentStatus.Text = UxText.Get("UxCode_Studio_RunChanged"); }
        finally { _updatingHistory = false; }
    }

    private bool CheckContext()
    {
        if (!CheckDocument()) return false;
        if (_progress.Context == CurrentContext()) return true;
        _agentPlan = null;
        RefreshAgentButtons();
        AgentStatus.Text = UxText.Get("UxCode_Studio_ContextChanged");
        return false;
    }

    private void RefreshAgentButtons()
    {
        var pending = _agentPlan is { } plan && _agentCursor < plan.StepCount && !_progress.Uncertain;
        AgentStepButton.IsEnabled = AgentRunButton.IsEnabled = AgentCancelButton.IsEnabled = pending && !_agentCancelled;
        AgentRetryButton.IsEnabled = AgentResumeButton.IsEnabled = pending && _agentCancelled;
    }

    private void OnAgentPlan(object sender, RoutedEventArgs e)
    {
        if (!EnsureWorkbench()) return;
        if (!CheckDocument()) return;
        _agentPlan = null;
        RefreshAgentButtons();
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentGoalRequired"); return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Id == SelectedBlockId ? BlockText.Text : b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (text.Length == 0) text = BlockText.Text;
        var profile = AgentPolicyStore.Resolve(_policy).EffectiveProfile;
        var mode = profile == AgentProfile.Safe ? "suggest" : "co_pilot";
        if (_stepsContext is not null && _stepsContext != CurrentContext())
        {
            AgentStatus.Text = UxText.Get("UxCode_Studio_ContextChanged");
            return;
        }
        if (_agentSteps.Count > 0)
        {
            var custom = WorkbenchJsonBoundary.CustomAgentPlan(goal, mode, SelectedDocId ?? "", _agentSteps, "ap_" + Guid.NewGuid().ToString("N"));
            var customCheck = _svc.Agent.Require().CheckPlanObject(WorkbenchJsonBoundary.AgentPlanObject(custom));
            if (!customCheck.Ok) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanCheckFailedPrefix") + UxText.ErrorStatus(customCheck.Error?.Code, customCheck.Error?.Message, customCheck.Error?.Fix); return; }
            _agentPlan = custom;
            AgentPlanList.Items.Clear();
            foreach (var step in _agentSteps)
                AgentPlanList.Items.Add((step.Id ?? "?") + " · " + (step.Tool ?? "?") + " · " + (step.Risk ?? "?"));
            _agentCursor = 0;
            _agentCancelled = false;
            if (!SaveAgentRun(replacePlan: true)) return;
            AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentPlanCheckedWriteFormat", _agentSteps.Count);
            return;
        }
        var plan = WorkbenchJsonBoundary.BuiltinAgentPlan(goal, mode, SelectedDocId ?? "", DocTitleText.Text, text, "ap_" + Guid.NewGuid().ToString("N"));
        var check = _svc.Agent.Require().CheckPlanObject(WorkbenchJsonBoundary.AgentPlanObject(plan));
        if (!check.Ok)
        {
            AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanCheckFailedPrefix") + UxText.ErrorStatus(check.Error?.Code, check.Error?.Message, check.Error?.Fix);
            return;
        }
        _agentPlan = plan;
        AgentPlanList.Items.Clear();
        AgentPlanList.Items.Add("s001 · fulltext-search · R0 · read");
        _agentCursor = 0;
        _agentCancelled = false;
        if (!SaveAgentRun(replacePlan: true)) return;
        AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanCheckedReadOnly");
    }

    private void OnAgentExport(object sender, RoutedEventArgs e)
    {
        if (!EnsureWorkbench()) return;
        if (string.IsNullOrWhiteSpace(ResultBox.Text)) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNeedResult"); return; }
        if (_svc.Workbench.Require().CurrentOutput is not { } current ||
            current.Markdown.ReplaceLineEndings() != ResultBox.Text.ReplaceLineEndings())
        {
            AgentStatus.Text = UxText.Get("UxCode_Studio_ResultMismatch");
            return;
        }
        var outDir = Path.Combine(HomePaths.DataHome(), "agent-exports", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(outDir);
        var plan = WorkbenchJsonBoundary.ExportAgentPlan(ResultBox.Text, outDir);
        var response = _svc.Agent.Require().ExecutePlanObject(WorkbenchJsonBoundary.AgentPlanObject(plan), AgentPolicyStore.ToGrant(_policy));
        AgentStatus.Text = response.Ok
            ? UxText.Get("UxCode_Workbench_AgentExportPrefix") + (WorkbenchViewParser.Verdict(response) ?? "?") + " · " + outDir
            : UxText.Get("UxCode_Workbench_AgentExportFailedPrefix") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix);
    }

    private void OnAgentReport(object sender, RoutedEventArgs e)
    {
        if (!EnsureWorkbench()) return;
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Id == SelectedBlockId ? BlockText.Text : b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (string.IsNullOrWhiteSpace(text)) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNoReportText"); return; }
        var resolved = AgentPolicyStore.Resolve(_policy);
        var outDir = resolved.ReadOnly ? null : Path.Combine(HomePaths.DataHome(), "agent-reports", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        var title = string.IsNullOrWhiteSpace(DocTitleText.Text) || DocTitleText.Text == UxText.Get("UxCode_Workbench_NoDocTitlePlaceholder") ? "Agent report" : DocTitleText.Text;
        var response = _svc.Production.Require().AgentReport(title, text, AgentPolicyStore.ToJson(_policy), WorkbenchJsonBoundary.ModuleObject(_module), outDir);
        if (!response.Ok)
        {
            AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentReportFailedPrefix") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix);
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
        if (!EnsureWorkbench() || !CheckDocument()) return;
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentGoalRequired"); return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Id == SelectedBlockId ? BlockText.Text : b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (string.IsNullOrWhiteSpace(text)) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNoReportText"); return; }
        if (_svc.Production is not { } production) { AgentStatus.Text = _svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"); return; }
        try
        {
            var steps = WorkbenchJsonBoundary.AutoAgentSteps(goal, SelectedDocId ?? "workbench", DocTitleText.Text,
                text, production);
            OnAgentClearSteps(this, new RoutedEventArgs());
            _stepsContext = CurrentContext();
            foreach (var step in steps) _agentSteps.Add(step);
        }
        catch (InvalidDataException ex) { AgentStatus.Text = ex.Message; return; }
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
        _agentPlan = null;
        RefreshAgentButtons();
        _agentSteps.Add(step);
        AgentStepList.Items.Add(step.Id + " · " + tool + " · " + (write ? "write" : "read") + " · " + (write ? "R1" : "R0"));
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentStepAddedFormat", tool);
    }

    private void OnAgentRemoveStep(object sender, RoutedEventArgs e)
    {
        if (_agentSteps.Count == 0) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNoSteps"); return; }
        _agentPlan = null;
        RefreshAgentButtons();
        _agentSteps.RemoveAt(_agentSteps.Count - 1);
        AgentStepList.Items.RemoveAt(AgentStepList.Items.Count - 1);
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentStepRemovedFormat", _agentSteps.Count);
    }

    private void OnAgentClearSteps(object sender, RoutedEventArgs e)
    {
        _agentPlan = null;
        RefreshAgentButtons();
        _agentSteps.Clear();
        _stepsContext = null;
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
        if (!AgentProgress.Valid(plan, _agentCursor) || _progress.Uncertain)
        {
            AgentStatus.Text = UxText.Get("UxCode_Studio_RunChanged");
            return;
        }
        var write = step.Tool is "assemble" or "export";
        if (!CheckContext()) return;
        if (!SaveAgentRun(write)) return;
        try
        {
            var one = WorkbenchJsonBoundary.SingleAgentStep(plan, _agentCursor);
            var response = _svc.Agent.Require().ExecutePlanObject(one, AgentPolicyStore.ToGrant(_policy));
            var executed = WorkbenchViewParser.AgentExecute(response);
            var ok = AgentProgress.Accepted(response, step);
            AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentStepProgressFormat", _agentCursor + 1,
                plan.StepCount, step.Tool, ok ? "ok" : response.Error?.Code ?? "paused");
            if (ok) _agentCursor++;
            else
            {
                _agentCancelled = true;
                AgentStatus.Text += " · " + UxText.Get("UxCode_Studio_StepPaused");
                if (response.Error is { } problem)
                    AgentStatus.Text += " · " + UxText.Get("UxCode_Workbench_AgentExecuteFailedPrefix") + problem.Message;
                else if (executed.Events.FirstOrDefault()?.Detail is { Length: > 0 } detail)
                    AgentStatus.Text += " · " + detail;
                if (write && executed.Events is not [{ Status: "skipped" }]) { StopUncertain(); return; }
            }
            if (!SaveAgentRun()) return;
            if (ok && _agentCursor == plan.StepCount)
                AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentExecutedFormat", "pass", _agentCursor);
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "agent-step");
            StopUncertain();
        }
    }

    private void OnAgentCancel(object sender, RoutedEventArgs e)
    {
        _agentCancelled = true;
        AgentStepButton.IsEnabled = false;
        AgentRunButton.IsEnabled = false;
        AgentCancelButton.IsEnabled = false;
        AgentResumeButton.IsEnabled = _agentPlan is not null;
        if (!SaveAgentRun()) return;
        AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentCancelledKeepDone");
    }

    private void OnAgentLoadRun(object sender, RoutedEventArgs e)
    {
        try
        {
            if (AgentHistory.SelectedItem is not ComboBoxItem { Tag: string file })
            {
                RefreshHistory();
                AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentNoSavedRun");
                return;
            }
            OnAgentClearSteps(this, e);
            AgentPlanList.Items.Clear();
            _progress = new AgentProgress(file);
            var run = _progress.Load();
            if (_progress.Uncertain) { StopUncertain(); return; }
            if (run is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentRunCorrupt"); return; }
            var plan = run.Plan;
            AgentGoalBox.Text = _progress.Goal;
            if (!CheckContext()) return;
            _agentPlan = plan;
            _agentCursor = run.Cursor;
            _agentCancelled = run.Cancelled;
            AgentPlanList.Items.Clear();
            if (plan.HasStepsArray)
                foreach (var step in plan.Steps)
                    if (step is not null)
                        AgentPlanList.Items.Add((step.Id ?? "?") + " · " + (step.Tool ?? "?"));
            RefreshAgentButtons();
            if (_agentCursor == plan.StepCount) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentAllStepsDone"); return; }
            AgentStatus.Text = _agentCancelled ? UxText.Format("UxCode_Workbench_AgentResumedCancelledFormat", _agentCursor) : UxText.Format("UxCode_Workbench_AgentResumedContinueFormat", _agentCursor);
        }
        catch (Exception ex) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentResumeFailedPrefix") + ex.Message; }
    }

    private void StopUncertain()
    {
        _agentPlan = null;
        RefreshAgentButtons();
        AgentStatus.Text = UxText.Get("UxCode_Studio_RunChanged");
    }

    private bool SaveAgentRun(bool pendingWrite = false, bool replacePlan = false)
    {
        if (_agentPlan is null) return false;
        try
        {
            if (!AgentProgress.Valid(_agentPlan, _agentCursor)) { StopUncertain(); return false; }
            if (replacePlan) _progress = AgentProgress.Start(AgentRunFolder, CurrentContext());
            var next = WorkbenchJsonBoundary.AgentRunJson(_agentPlan, _agentCursor, _agentCancelled, DateTimeOffset.UtcNow.ToString("O"));
            _progress.Save(next, pendingWrite, replacePlan);
            if (!pendingWrite) ReflectProgress();
            RefreshAgentButtons();
            return true;
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "save-agent");
            StopUncertain();
            return false;
        }
    }

    private void OnAgentResume(object sender, RoutedEventArgs e)
    {
        if (_agentPlan is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_AgentPlanNotGenerated"); return; }
        if (!CheckContext()) return;
        _agentCancelled = false;
        AgentStepButton.IsEnabled = _agentPlan.HasStepsArray && _agentCursor < _agentPlan.StepCount;
        AgentRunButton.IsEnabled = true;
        AgentCancelButton.IsEnabled = true;
        AgentResumeButton.IsEnabled = false;
        if (!SaveAgentRun()) return;
        AgentStatus.Text = UxText.Format("UxCode_Workbench_AgentContinueNextFormat", _agentCursor + 1);
    }

    private void OnAgentExecute(object sender, RoutedEventArgs e)
    {
        if (_agentCancelled && ReferenceEquals(sender, AgentRetryButton)) OnAgentResume(sender, e);
        if (_agentPlan is null || _agentCancelled) return;
        var plan = _agentPlan;
        for (var i = 0; i < 10 && _agentCursor < plan.StepCount; i++)
        {
            var before = _agentCursor;
            OnAgentStep(sender, e);
            if (_agentPlan != plan || _agentCancelled || _agentCursor == before) return;
        }
    }

    private void FillAdeNodes(WorkbenchGraphView graph)
    {
        CancelAdeMove();
        var changed = _adeGraphDigest != graph.Digest || _graphDocument != _openedDocId;
        if (changed)
        {
            _focusedNode = null;
            _beforeFocus = null;
            _blockOrder.Clear();
            RememberPreviousLayout(_openedDocId == _graphDocument);
            _adeScope = null;
            _nodeBack.Clear();
            _focusedBack.Clear();
            _adeManualPositions.Clear();
            _adeViewUndoStack.Clear();
            _adeViewRedoStack.Clear();
            _adeGraphDigest = graph.Digest;
            RetryLayout.Visibility = Visibility.Collapsed;
            _routeOffsets.Clear();
            ClearGroupView();
            _graphDocument = _openedDocId;
            foreach (var pair in _adePositionStore.Load(_adeGraphDigest)) _adeManualPositions[pair.Key] = pair.Value;
            UpdateAdeUndoButton();
        }
        _adeNodes.Clear();
        _adeChildren.Clear();
        _adeEdges = graph.Edges.ToList();
        var projection = AdeGraphProjector.Project(graph);
        // Native graph order follows document and block order. The projection's label
        // sort places "49" before "4", which makes adjacent paragraphs hard to follow.
        var byId = projection.Nodes.DistinctBy(n => n.NodeId).ToDictionary(n => n.NodeId);
        int ordinal = 0;
        _blockOrder.Clear();
        foreach (var source in graph.Nodes)
        {
            if (!byId.Remove(source.Id, out var node)) continue;
            if (node.Type == "artifact") ordinal = 0;
            if (node.Type == "block") _blockOrder[node.NodeId] = ++ordinal;
            _adeNodes.Add(node);
        }
        foreach (var pair in projection.Children) _adeChildren[pair.Key] = pair.Value;
        IndexNodeRelations();
        ApplyAdeFilter();
    }

    private void OnGranularityChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_nodeFiltering) return;
        if (_initialized && GranularityBox is not null) AppSettings.SetWorkbenchAdeGranularity(GranularityBox.SelectedIndex);
        ApplyAdeFilter(announce: true);
    }

    /// <summary>统一视图的粒度过滤：同一份图按对象类型收窄；计数写在状态栏。</summary>
    private void ApplyAdeFilter(bool announce = false, NodeView? restore = null)
    {
        // XAML 解析期 GranularityBox.SelectedIndex 会先于 AdeGraphList 触发一次。
        if (AdeGraphList is null || GranularityBox is null || NodeLinks is null) return;
        _nodeSearchDelay?.Stop();
        CancelAdeMove();
        _appliedNodeSearch = NodeSearch.Text;
        var search = _appliedNodeSearch.Trim();
        _nodeFiltering = true;
        _adeView.Clear();
        AdeGraphList.Items.Clear();
        var filter = (GranularityBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? UxText.Get("UxCode_Workbench_AgentFilterAll");
        HashSet<string>? allowed = null;
        if (_focusedNode != null && _links.TryGetValue(_focusedNode, out var incident))
        {
            allowed = incident.Select(edge => edge.From == _focusedNode ? edge.To : edge.From).ToHashSet();
            allowed.Add(_focusedNode);
        }
        else if (_adeScope is not null)
            allowed = AdeGraphView.ScopeClosure(_adeChildren, _adeScope);
        foreach (var node in _adeNodes)
        {
            if (allowed is not null && !allowed.Contains(node.NodeId)) continue;
            if (search.Length != 0 && !new[] { node.Label, node.Ref, node.Type, node.NodeId, NodeTypeLabel(node) }.Any(t => t.Contains(search, StringComparison.OrdinalIgnoreCase))) continue;
            var match = GranularityBox.SelectedIndex <= 0 ? true
                : filter == "evidence" ? node.Type is "annotation" or "claim"
                : string.Equals(node.Type, filter, StringComparison.OrdinalIgnoreCase);
            if (!match) continue;
            _adeView.Add(node);
            var depthLevel = node.Depth + 1;
            var info = NodeCaption(node) + " · " + UxText.Format("UxCode_Workbench_AdeDepthFormat", depthLevel);
            var row = new StackPanel { Spacing = 2, Padding = new Thickness(0, 5, 0, 5) };
            row.Children.Add(new TextBlock { Text = node.Label, TextTrimming = TextTrimming.CharacterEllipsis,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
            row.Children.Add(new TextBlock { Text = info, Style = (Style)Resources["WbMeta"] });
            var item = new ListViewItem { Content = row, HorizontalContentAlignment = HorizontalAlignment.Stretch };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(item, node.Label + " · " + info);
            ToolTipService.SetToolTip(item, node.Label + Environment.NewLine + node.Ref);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetHelpText(item, node.Ref + AdeRelationSummary(node.NodeId));
            AdeGraphList.Items.Add(item);
        }
        AdeGraphList.SelectedIndex = _adeView.FindIndex(n => n.NodeId == _selectedNodeId);
        _nodeFiltering = false;
        RenderAdeCanvas();
        ShowNodeSelection(restore);
        UpdateNodeCounts();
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
                if (File.Exists(target))
                    target = Path.Combine(dir, Guid.NewGuid().ToString("N") + "-" + Path.GetFileName(file.Path));
                File.Copy(file.Path, target, overwrite: false);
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
        if (!EnsureWorkbench()) return;
        var doc = SelectedDocId;
        if (doc is null) { AgentStatus.Text = UxText.Get("UxCode_Workbench_SelectDocumentFirst"); return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "ccos", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var block = SelectedBlockId;
        var response = _svc.IadeWorkspace.Require().CreateCcosTask(doc, outDir, block is null ? null : new[] { block });
        AgentStatus.Text = response.Ok
            ? UxText.Get("UxCode_Workbench_AgentCcosTaskPrefix") + (WorkbenchViewParser.Path(response) ?? outDir)
            : UxText.Get("UxCode_Workbench_AgentCcosDispatchFailedPrefix") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix);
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
                : UxText.Get("UxCode_Workbench_AgentCcosImportFailedPrefix") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix);
            if (response.Ok) OnDocSelected(this, null!);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnCcosImport"); }
    }

    private void OnAdeNodeSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_nodeFiltering) return;
        CancelAdeMove();
        _selectedNodeId = SelectedNode?.NodeId;
        UpdateAdeCanvasSelection();
        ShowNodeSelection();
        RevealSelection();
    }

}
