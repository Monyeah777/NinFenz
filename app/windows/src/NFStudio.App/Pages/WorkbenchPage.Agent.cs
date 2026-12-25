using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private void OnAgentPlan(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? "core 未加载"; return; }
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = "先写目标"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b["text"]?.GetValue<string>() ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (text.Length == 0) text = BlockText.Text;
        var profile = AgentPolicyStore.Resolve(_policy).EffectiveProfile;
        var mode = profile == AgentProfile.Safe ? "suggest" : "co_pilot";
        if (_agentSteps.Count > 0)
        {
            var steps = new JsonArray();
            foreach (var step in _agentSteps) steps.Add(step.DeepClone());
            var custom = new JsonObject
            {
                ["schema"] = "nf-agent-plan/1",
                ["id"] = "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"),
                ["goal"] = goal,
                ["mode"] = mode,
                ["context"] = new JsonObject { ["selection"] = SelectedDocId ?? "" },
                ["steps"] = steps,
                ["budget"] = new JsonObject { ["max_steps"] = Math.Max(1, _agentSteps.Count), ["max_tokens"] = 4000, ["max_seconds"] = 120 },
                ["permissions"] = new JsonObject { ["profile"] = mode, ["scopes"] = new JsonArray { "draft", "project" } },
                ["status"] = "planned"
            };
            var customCheck = _svc.Agent.Require().CheckPlanObject(custom);
            if (!customCheck.Ok) { AgentStatus.Text = "计划校验失败：" + customCheck.Error?.Code + " " + customCheck.Error?.Message; return; }
            _agentPlan = custom;
            AgentPlanList.Items.Clear();
            foreach (var step in _agentSteps)
                AgentPlanList.Items.Add((step["id"]?.GetValue<string>() ?? "?") + " · " + (step["tool"]?.GetValue<string>() ?? "?") + " · " + (step["risk"]?.GetValue<string>() ?? "?"));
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
        var plan = AgentPlanFactory.BuiltinPlan(goal, mode, SelectedDocId ?? "", DocTitleText.Text, text, "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"));
        var check = _svc.Agent.Require().CheckPlanObject(plan);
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
        var plan = new JsonObject
        {
            ["schema"] = "nf-agent-plan/1",
            ["id"] = "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"),
            ["goal"] = "导出当前工作台结果",
            ["mode"] = "co_pilot",
            ["steps"] = new JsonArray
            {
                new JsonObject
                {
                    ["id"] = "s001", ["tool"] = "export",
                    ["args"] = new JsonObject
                    {
                        ["format"] = "md", ["markdown"] = ResultBox.Text,
                        ["title"] = "Workbench result", ["out_dir"] = outDir
                    },
                    ["effect"] = "write", ["risk"] = "R1", ["reversible"] = true
                }
            },
            ["budget"] = new JsonObject { ["max_steps"] = 1, ["max_tokens"] = 1000, ["max_seconds"] = 30 },
            ["permissions"] = new JsonObject { ["profile"] = "co_pilot", ["scopes"] = new JsonArray { "draft", "project" } },
            ["status"] = "planned"
        };
        var response = _svc.Agent.Require().ExecutePlanObject(plan, AgentPolicyStore.ToGrant(_policy));
        AgentStatus.Text = response.Ok
            ? "Agent 导出：" + (response.Result?["verdict"]?.GetValue<string>() ?? "?") + " · " + outDir
            : "Agent 导出失败：" + response.Error?.Code + " " + response.Error?.Message;
    }

    private void OnAgentReport(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AgentStatus.Text = _svc.Error ?? "core 未加载"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b["text"]?.GetValue<string>() ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (string.IsNullOrWhiteSpace(text)) { AgentStatus.Text = "没有可生成正文"; return; }
        var resolved = AgentPolicyStore.Resolve(_policy);
        var outDir = resolved.ReadOnly ? null : Path.Combine(HomePaths.DataHome(), "agent-reports", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        var title = string.IsNullOrWhiteSpace(DocTitleText.Text) || DocTitleText.Text == "未选择文档" ? "Agent report" : DocTitleText.Text;
        var response = _svc.Production.Require().AgentReport(title, text, AgentPolicyStore.ToJson(_policy), _module, outDir);
        if (!response.Ok)
        {
            AgentStatus.Text = "Agent 报告失败：" + response.Error?.Code + " " + response.Error?.Message;
            return;
        }
        ResultBox.Text = response.Result?["markdown"]?.GetValue<string>() ?? "";
        PlanList.Items.Clear();
        if (response.Result?["plan"]?["steps"] is JsonArray steps)
            foreach (var step in steps.OfType<JsonObject>())
                PlanList.Items.Add((step["id"]?.GetValue<string>() ?? "?") + " · " + (step["executor"]?.GetValue<string>() ?? "?"));
        AgentStatus.Text = outDir is null
            ? "Agent 生成报告（Safe 只读，未导出）"
            : "Agent 生成报告并导出：" + outDir;
    }

    private void OnAgentAutoPlan(object sender, RoutedEventArgs e)
    {
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = "先写目标"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b["text"]?.GetValue<string>() ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        OnAgentClearSteps(this, new RoutedEventArgs());
        foreach (var stepNode in AgentPlanFactory.AutoPlanSteps(goal, SelectedDocId ?? "workbench", DocTitleText.Text, text))
            if (stepNode is JsonObject step) _agentSteps.Add(step);
        AgentStepList.Items.Clear();
        foreach (var step in _agentSteps)
            AgentStepList.Items.Add(step["id"]?.GetValue<string>() + " · " + step["tool"]?.GetValue<string>());
        OnAgentPlan(this, new RoutedEventArgs());
        AgentStatus.Text = $"自动编排：{_agentSteps.Count} 步；" + AgentStatus.Text;
    }

    private void OnAgentAddStep(object sender, RoutedEventArgs e)
    {
        var tool = (AgentToolBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "fulltext-search";
        JsonObject args;
        var raw = AgentArgsBox.Text.Trim();
        if (raw.Length == 0) args = new JsonObject();
        else
        {
            try { args = JsonNode.Parse(raw) as JsonObject ?? new JsonObject { ["value"] = raw }; }
            catch (Exception ex) { AgentStatus.Text = "参数不是 JSON：" + ex.Message; return; }
        }
        var write = tool is "assemble" or "export";
        var step = new JsonObject
        {
            ["id"] = "s" + (_agentSteps.Count + 1).ToString("000"),
            ["tool"] = tool,
            ["args"] = args,
            ["effect"] = write ? "write" : "read",
            ["risk"] = write ? "R1" : "R0",
            ["reversible"] = true,
            ["status"] = "pending"
        };
        _agentSteps.Add(step);
        AgentStepList.Items.Add(step["id"]?.GetValue<string>() + " · " + tool + " · " + (write ? "write" : "read") + " · " + (write ? "R1" : "R0"));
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
        if (_agentPlan["steps"] is not JsonArray steps || _agentCursor >= steps.Count)
        {
            AgentStatus.Text = "所有步骤已执行";
            AgentStepButton.IsEnabled = false;
            return;
        }
        var step = steps[_agentCursor] as JsonObject;
        if (step is null) { AgentStatus.Text = "步骤格式错误"; return; }
        var one = _agentPlan.DeepClone().AsObject();
        one["steps"] = new JsonArray { step.DeepClone() };
        if (one["budget"] is JsonObject budget) budget["max_steps"] = 1;
        var response = _svc.Agent.Require().ExecutePlanObject(one, AgentPolicyStore.ToGrant(_policy));
        var verdict = response.Ok ? (response.Result?["verdict"]?.GetValue<string>() ?? "?") : "error";
        AgentStatus.Text = $"步骤 {_agentCursor + 1}/{steps.Count} · {step["tool"]?.GetValue<string>()} · {verdict}";
        _agentCursor++;
        SaveAgentRun();
        if (_agentCursor >= steps.Count) AgentStepButton.IsEnabled = false;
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
            var node = JsonNode.Parse(File.ReadAllText(AgentRunPath)) as JsonObject;
            if (node?["plan"] is not JsonObject plan) { AgentStatus.Text = "Agent 运行文件损坏"; return; }
            _agentPlan = plan;
            _agentCursor = node["cursor"]?.GetValue<int>() ?? 0;
            _agentCancelled = node["cancelled"]?.GetValue<bool>() ?? false;
            AgentPlanList.Items.Clear();
            if (plan["steps"] is JsonArray steps)
                foreach (var step in steps.OfType<JsonObject>())
                    AgentPlanList.Items.Add((step["id"]?.GetValue<string>() ?? "?") + " · " + (step["tool"]?.GetValue<string>() ?? "?"));
            AgentRunButton.IsEnabled = true;
            AgentStepButton.IsEnabled = !_agentCancelled && _agentCursor < (plan["steps"] as JsonArray)?.Count;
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
            var payload = new JsonObject
            {
                ["plan"] = _agentPlan.DeepClone(),
                ["cursor"] = _agentCursor,
                ["cancelled"] = _agentCancelled,
                ["saved_at"] = DateTimeOffset.UtcNow.ToString("O")
            };
            AtomicFile.WriteAllText(AgentRunPath, payload.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    private void OnAgentResume(object sender, RoutedEventArgs e)
    {
        if (_agentPlan is null) { AgentStatus.Text = "先生成计划"; return; }
        _agentCancelled = false;
        AgentStepButton.IsEnabled = _agentPlan["steps"] is JsonArray steps && _agentCursor < steps.Count;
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
        var response = _svc.Agent.Require().ExecutePlanObject(_agentPlan, AgentPolicyStore.ToGrant(_policy));
        if (!response.Ok)
        {
            AgentStatus.Text = "执行失败：" + response.Error?.Code + " " + response.Error?.Message;
            return;
        }
        var verdict = response.Result?["verdict"]?.GetValue<string>() ?? "?";
        var events = response.Result?["events"] as JsonArray;
        _agentCursor = (_agentPlan["steps"] as JsonArray)?.Count ?? _agentCursor;
        SaveAgentRun();
        AgentStatus.Text = $"执行 {verdict}，事件 {events?.Count ?? 0}；可重试。";
        AgentPlanList.Items.Clear();
        if (events is not null)
            foreach (var ev in events.OfType<JsonObject>())
                AgentPlanList.Items.Add((ev["step_id"]?.GetValue<string>() ?? "?") + " · " + (ev["status"]?.GetValue<string>() ?? "?") + " · " + (ev["tool"]?.GetValue<string>() ?? "?"));
    }

    private void FillAdeNodes(NFStudio.CoreClient.CoreResponse response)
    {
        _adeNodes.Clear();
        _adeChildren.Clear();
        _adeScope = null;
        AdeGraphList.Items.Clear();
        _adeGraphDigest = response.Result?["graph"]?["digest"]?.GetValue<string>();
        if (response.Result?["graph"]?["nodes"] is not JsonArray nodes) return;
        var types = new Dictionary<string, string>();
        var labels = new Dictionary<string, string>();
        var parentOf = new Dictionary<string, string>();
        var docOf = new Dictionary<string, string>();
        var raw = new List<(string Id, string Type, string Label, string Ref, string Digest)>();
        foreach (var node in nodes.OfType<JsonObject>())
        {
            var id = node["id"]?.GetValue<string>() ?? "";
            var type = node["type"]?.GetValue<string>() ?? "?";
            var label = node["label"]?.GetValue<string>() ?? "";
            var @ref = node["ref"]?.GetValue<string>() ?? "";
            var digest = node["digest"]?.GetValue<string>() ?? "";
            if (id.Length == 0) continue;
            raw.Add((id, type, label, @ref, digest));
            types[id] = type;
            labels[id] = label;
        }
        if (response.Result?["graph"]?["edges"] is JsonArray edges)
        {
            foreach (var edge in edges.OfType<JsonObject>())
            {
                var from = edge["from"]?.GetValue<string>() ?? "";
                var to = edge["to"]?.GetValue<string>() ?? "";
                var kind = edge["kind"]?.GetValue<string>() ?? "";
                if (from.Length == 0 || to.Length == 0) continue;
                if (kind == "contains") { docOf[to] = from; if (!_adeChildren.TryGetValue(from, out var kids)) _adeChildren[from] = kids = new(); if (!kids.Contains(to)) kids.Add(to); }
                else if (kind is "annotates" or "derived_from") parentOf[from] = to;
            }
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
                _artifacts.RemoveAll(a => a["id"]?.GetValue<string>() == id);
                _artifacts.Add(new JsonObject
                {
                    ["id"] = id, ["type"] = type, ["label"] = Path.GetFileName(target),
                    ["digest"] = digest, ["ref"] = target
                });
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
            ? "CCOS 任务：" + (response.Result?["path"]?.GetValue<string>() ?? outDir)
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
                ? "CCOS 结果已导入：" + (response.Result?["imported"]?.GetValue<int>() ?? 0) + " 条"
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
