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
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? "core 未加载"; return; }
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = "先写目标"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (text.Length == 0) text = BlockText.Text;
        var profile = AgentPolicyStore.Resolve(_policy).EffectiveProfile;
        var mode = profile == AgentProfile.Safe ? "suggest" : "co_pilot";
        if (_agentSteps.Count > 0)
        {
            var custom = WorkbenchJsonBoundary.CustomAgentPlan(goal, mode, SelectedDocId ?? "", _agentSteps, "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"));
            var customCheck = _svc.Agent.Require().CheckPlanObject(WorkbenchJsonBoundary.AgentPlanObject(custom));
            if (!customCheck.Ok) { AgentStatus.Text = "计划校验失败：" + customCheck.Error?.Code + " " + customCheck.Error?.Message; return; }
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
            AgentStatus.Text = $"计划已校验：{_agentSteps.Count} 步；写工具需要当前 grant。";
            return;
        }
        var plan = WorkbenchJsonBoundary.BuiltinAgentPlan(goal, mode, SelectedDocId ?? "", DocTitleText.Text, text, "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"));
        var check = _svc.Agent.Require().CheckPlanObject(WorkbenchJsonBoundary.AgentPlanObject(plan));
        if (!check.Ok)
        {
            AgentStatus.Text = "计划校验失败：" + check.Error?.Code + " " + check.Error?.Message;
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
        AgentStatus.Text = "计划已校验；可执行只读工具。";
    }

    private void OnAgentExport(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? "core 未加载"; return; }
        if (string.IsNullOrWhiteSpace(ResultBox.Text)) { AgentStatus.Text = "先生成/装配结果"; return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "agent-exports", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var plan = WorkbenchJsonBoundary.ExportAgentPlan(ResultBox.Text, outDir);
        var response = _svc.Agent.Require().ExecutePlanObject(WorkbenchJsonBoundary.AgentPlanObject(plan), AgentPolicyStore.ToGrant(_policy));
        AgentStatus.Text = response.Ok
            ? "Agent 导出：" + (WorkbenchViewParser.Verdict(response) ?? "?") + " · " + outDir
            : "Agent 导出失败：" + response.Error?.Code + " " + response.Error?.Message;
    }

    private void OnAgentReport(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? "core 未加载"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (string.IsNullOrWhiteSpace(text)) { AgentStatus.Text = "没有可生成正文"; return; }
        var resolved = AgentPolicyStore.Resolve(_policy);
        var outDir = resolved.ReadOnly ? null : Path.Combine(HomePaths.DataHome(), "agent-reports", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        var title = string.IsNullOrWhiteSpace(DocTitleText.Text) || DocTitleText.Text == "未选择文档" ? "Agent report" : DocTitleText.Text;
        var response = _svc.Production.Require().AgentReport(title, text, AgentPolicyStore.ToJson(_policy), WorkbenchJsonBoundary.ModuleObject(_module), outDir);
        if (!response.Ok)
        {
            AgentStatus.Text = "Agent 报告失败：" + response.Error?.Code + " " + response.Error?.Message;
            return;
        }
        var report = WorkbenchViewParser.AgentReport(response);
        ResultBox.Text = report.Markdown;
        PlanList.Items.Clear();
        foreach (var step in report.PlanSteps)
            PlanList.Items.Add((step.Id ?? "?") + " · " + (step.Executor ?? "?"));
        AgentStatus.Text = outDir is null
            ? "Agent 生成报告（Safe 只读，未导出）"
            : "Agent 生成报告并导出：" + outDir;
    }

    private void OnAgentAutoPlan(object sender, RoutedEventArgs e)
    {
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = "先写目标"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b.Text ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        OnAgentClearSteps(this, new RoutedEventArgs());
        foreach (var step in WorkbenchJsonBoundary.AutoAgentSteps(goal, SelectedDocId ?? "workbench", DocTitleText.Text, text))
            _agentSteps.Add(step);
        AgentStepList.Items.Clear();
        foreach (var step in _agentSteps)
            AgentStepList.Items.Add(step.Id + " · " + step.Tool);
        OnAgentPlan(this, new RoutedEventArgs());
        AgentStatus.Text = $"自动编排：{_agentSteps.Count} 步；" + AgentStatus.Text;
    }

    private void OnAgentAddStep(object sender, RoutedEventArgs e)
    {
        var tool = (AgentToolBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "fulltext-search";
        string argsJson;
        var raw = AgentArgsBox.Text.Trim();
        try { argsJson = WorkbenchJsonBoundary.NormalizeAgentArgs(raw); }
        catch (Exception ex) { AgentStatus.Text = "参数不是 JSON：" + ex.Message; return; }
        var write = tool is "assemble" or "export";
        var step = WorkbenchJsonBoundary.CreateAgentStep("s" + (_agentSteps.Count + 1).ToString("000"), tool, argsJson, write);
        _agentSteps.Add(step);
        AgentStepList.Items.Add(step.Id + " · " + tool + " · " + (write ? "write" : "read") + " · " + (write ? "R1" : "R0"));
        AgentStatus.Text = "已加步骤 " + tool + "；点“生成计划”校验。";
    }

    private void OnAgentRemoveStep(object sender, RoutedEventArgs e)
    {
        if (_agentSteps.Count == 0) { AgentStatus.Text = "没有步骤"; return; }
        _agentSteps.RemoveAt(_agentSteps.Count - 1);
        AgentStepList.Items.RemoveAt(AgentStepList.Items.Count - 1);
        AgentStatus.Text = "已移除最后一步；剩余 " + _agentSteps.Count;
    }

    private void OnAgentClearSteps(object sender, RoutedEventArgs e)
    {
        _agentSteps.Clear();
        AgentStepList.Items.Clear();
        AgentStatus.Text = "步骤已清空。";
    }

    private void OnAgentStep(object sender, RoutedEventArgs e)
    {
        if (_agentPlan is null) { AgentStatus.Text = "先生成计划"; return; }
        if (_agentCancelled) { AgentStatus.Text = "已取消；请重新生成计划"; return; }
        var plan = _agentPlan;
        if (!plan.HasStepsArray || _agentCursor >= plan.StepCount)
        {
            AgentStatus.Text = "所有步骤已执行";
            AgentStepButton.IsEnabled = false;
            return;
        }
        var step = plan.Steps[_agentCursor];
        if (step is null) { AgentStatus.Text = "步骤格式错误"; return; }
        var one = WorkbenchJsonBoundary.SingleAgentStep(plan, _agentCursor);
        var response = _svc.Agent.Require().ExecutePlanObject(one, AgentPolicyStore.ToGrant(_policy));
        var verdict = response.Ok ? (WorkbenchViewParser.Verdict(response) ?? "?") : "error";
        AgentStatus.Text = $"步骤 {_agentCursor + 1}/{plan.StepCount} · {step.Tool} · {verdict}";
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
        AgentStatus.Text = "Agent 已取消；已完成的步骤保留";
    }

    private void OnAgentLoadRun(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!File.Exists(AgentRunPath)) { AgentStatus.Text = "没有已保存的 Agent 运行"; return; }
            var run = WorkbenchJsonBoundary.ParseAgentRun(File.ReadAllText(AgentRunPath));
            if (run is null) { AgentStatus.Text = "Agent 运行文件损坏"; return; }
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
            AgentStatus.Text = $"已恢复：游标 {_agentCursor} · {(_agentCancelled ? "已取消" : "可继续")}";
        }
        catch (Exception ex) { AgentStatus.Text = "恢复失败：" + ex.Message; }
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
        if (_agentPlan is null) { AgentStatus.Text = "先生成计划"; return; }
        _agentCancelled = false;
        AgentStepButton.IsEnabled = _agentPlan.HasStepsArray && _agentCursor < _agentPlan.StepCount;
        AgentRunButton.IsEnabled = true;
        AgentCancelButton.IsEnabled = true;
        AgentResumeButton.IsEnabled = false;
        SaveAgentRun();
        AgentStatus.Text = $"已继续；下一步 {_agentCursor + 1}";
    }

    private void OnAgentExecute(object sender, RoutedEventArgs e)
    {
        _agentCancelled = false;
        if (_agentPlan is null) { AgentStatus.Text = "先生成计划"; return; }
        var response = _svc.Agent.Require().ExecutePlanObject(WorkbenchJsonBoundary.AgentPlanObject(_agentPlan), AgentPolicyStore.ToGrant(_policy));
        if (!response.Ok)
        {
            AgentStatus.Text = "执行失败：" + response.Error?.Code + " " + response.Error?.Message;
            return;
        }
        var executed = WorkbenchViewParser.AgentExecute(response);
        var verdict = executed.Verdict;
        _agentCursor = _agentPlan.HasStepsArray ? _agentPlan.StepCount : _agentCursor;
        SaveAgentRun();
        AgentStatus.Text = $"执行 {verdict}，事件 {executed.EventCount ?? 0}；可重试。";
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
        var types = new Dictionary<string, string>();
        var labels = new Dictionary<string, string>();
        var parentOf = new Dictionary<string, string>();
        var docOf = new Dictionary<string, string>();
        var raw = new List<(string Id, string Type, string Label, string Ref, string Digest)>();
        foreach (var node in graph.Nodes)
        {
            var id = node.Id;
            var type = node.Type;
            var label = node.Label;
            var @ref = node.Ref;
            var digest = node.Digest;
            if (id.Length == 0) continue;
            raw.Add((id, type, label, @ref, digest));
            types[id] = type;
            labels[id] = label;
        }
        foreach (var edge in graph.Edges)
        {
            var from = edge.From;
            var to = edge.To;
            var kind = edge.Kind;
            if (from.Length == 0 || to.Length == 0) continue;
            if (kind == "contains") { docOf[to] = from; if (!_adeChildren.TryGetValue(from, out var kids)) _adeChildren[from] = kids = new(); if (!kids.Contains(to)) kids.Add(to); }
            else if (kind is "annotates" or "derived_from") parentOf[from] = to;
        }
        string RootOf(string id, HashSet<string> seen)
        {
            if (!seen.Add(id)) return id;
            if (types.TryGetValue(id, out var type) && type is "document" or "module" or "artifact" or "code" or "dataset") return id;
            if (parentOf.TryGetValue(id, out var target)) return RootOf(target, seen);
            if (docOf.TryGetValue(id, out var doc)) return doc;
            return id;
        }
        int DepthOf(string id, HashSet<string> seen)
        {
            if (!seen.Add(id)) return 0;
            if (types.TryGetValue(id, out var type) && type is "document" or "module" or "artifact" or "code" or "dataset") return 0;
            if (parentOf.TryGetValue(id, out var target)) return DepthOf(target, seen) + 1;
            if (docOf.ContainsKey(id)) return 1;
            return 0;
        }
        foreach (var item in raw)
        {
            var depth = DepthOf(item.Id, new HashSet<string>());
            _adeNodes.Add(new AdeNode(item.Id, item.Type, item.Label, item.Ref, item.Digest, depth));
        }
        _adeNodes.Sort((a, b) =>
        {
            var rootA = RootOf(a.NodeId, new HashSet<string>());
            var rootB = RootOf(b.NodeId, new HashSet<string>());
            var cmp = string.CompareOrdinal(rootA, rootB);
            if (cmp != 0) return cmp;
            cmp = a.Depth.CompareTo(b.Depth);
            if (cmp != 0) return cmp;
            cmp = string.CompareOrdinal(a.Type, b.Type);
            return cmp != 0 ? cmp : string.CompareOrdinal(labels.GetValueOrDefault(a.NodeId, ""), labels.GetValueOrDefault(b.NodeId, ""));
        });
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
        var filter = (GranularityBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "全部";
        HashSet<string>? allowed = null;
        if (_adeScope is not null)
            allowed = AdeGraphView.ScopeClosure(_adeChildren, _adeScope);
        foreach (var node in _adeNodes)
        {
            if (allowed is not null && !allowed.Contains(node.NodeId)) continue;
            var match = filter == "全部" ? true
                : filter == "evidence" ? node.Type is "annotation" or "claim"
                : string.Equals(node.Type, filter, StringComparison.OrdinalIgnoreCase);
            if (!match) continue;
            _adeView.Add(node);
            AdeGraphList.Items.Add(new string(' ', Math.Min(node.Depth, 6) * 2) + node.Type + " · " + node.Label);
        }
        var firstBlock = _adeView.FindIndex(n => n.Type == "block");
        if (firstBlock >= 0) AdeGraphList.SelectedIndex = firstBlock;
        else if (_adeView.Count > 0) AdeGraphList.SelectedIndex = 0;
        if (announce) AdeStatus.Text = $"对象 {_adeView.Count}/{_adeNodes.Count}（粒度：{filter}）";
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
                AdeStatus.Text = "已挂 " + type + " artifact：" + target;
            }
            catch (Exception ex)
            {
                AdeStatus.Text = "挂 artifact 失败：" + ex.Message;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnAttachArtifact"); }
    }

    private void OnCcosTask(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? "core 未加载"; return; }
        var doc = SelectedDocId;
        if (doc is null) { AgentStatus.Text = "先选择文档"; return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "ccos", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var block = SelectedBlockId;
        var response = _svc.IadeWorkspace.Require().CreateCcosTask(doc, outDir, block is null ? null : new[] { block });
        AgentStatus.Text = response.Ok
            ? "CCOS 任务：" + (WorkbenchViewParser.Path(response) ?? outDir)
            : "CCOS 派单失败：" + response.Error?.Code + " " + response.Error?.Message;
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
                ? "CCOS 结果已导入：" + (WorkbenchViewParser.ImportedCount(response) ?? 0) + " 条"
                : "CCOS 导入失败：" + response.Error?.Code + " " + response.Error?.Message;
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
                    AdeStatus.Text += " · 已载入编辑器";
                }
            }
            catch (Exception ex)
            {
                AdeStatus.Text += " · 载入失败：" + ex.Message;
            }
        }
        else
        {
            SetCodeMode(false, "");
        }
    }

}
