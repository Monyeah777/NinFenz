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
    private void OnAssemble(object sender, RoutedEventArgs e) => RunAssemble(false);
    private void OnAssembleAll(object sender, RoutedEventArgs e) => RunAssemble(true);

    private void RunAssemble(bool allSources)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var sourceTexts = new List<string>();
        var claims = new List<JsonObject>();
        if (EvidenceToggle.IsOn)
        {
            var claimResponse = _svc.IadeWorkspace.Require().ClaimList();
            if (claimResponse.Ok && claimResponse.Result?["claims"] is JsonArray rows)
                claims.AddRange(rows.OfType<JsonObject>());
        }
        void AddBlock(JsonObject block)
        {
            var text = block["text"]?.GetValue<string>() ?? "";
            if (!string.IsNullOrWhiteSpace(text)) sourceTexts.Add(text);
        }
        if (allSources)
        {
            foreach (var doc in _documents)
            {
                var id = doc["id"]?.GetValue<string>();
                if (string.IsNullOrWhiteSpace(id)) continue;
                var opened = _svc.IadeWorkspace.Require().Open(id);
                if (opened.Result?["blocks"] is JsonArray blocks)
                    foreach (var block in blocks.OfType<JsonObject>()) AddBlock(block);
            }
        }
        else
        {
            foreach (var block in _blocks) AddBlock(block);
        }
        var text = string.Join(Environment.NewLine + Environment.NewLine, sourceTexts);
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (string.IsNullOrWhiteSpace(text)) { AssembleStatus.Text = "没有可装配正文"; return; }
        var title = allSources ? "三源合并报告"
            : (string.IsNullOrWhiteSpace(DocTitleText.Text) || DocTitleText.Text == "未选择文档" ? "Workbench 报告" : DocTitleText.Text);
        var workbench = _svc.Workbench!;
        workbench.Title = title;
        workbench.SetText(text);
        if (!workbench.Build(claims, _assembleInputs))
        {
            AssembleStatus.Text = workbench.Error ?? "装配失败";
            return;
        }
        ResultBox.Text = workbench.Markdown;
        PlanList.Items.Clear();
        if (workbench.LastPlan?["steps"] is JsonArray steps)
            foreach (var step in steps.OfType<JsonObject>())
                PlanList.Items.Add(WorkbenchPlanText.StepLine(step));
        var planSchema = workbench.LastPlan?["schema"]?.GetValue<string>() ?? "?";
        var metaDigest = workbench.LastMeta?["markdown_digest"]?.GetValue<string>() ?? "";
        if (workbench.LastPlan is not null && workbench.LastSpec is not null)
        {
            var validation = _svc.Production.Require().Validate(workbench.Markdown, workbench.LastSpec, workbench.LastPlan, "L0");
            if (validation.Ok)
            {
                var moduleCount = workbench.LastPlan?["modules"]?.AsArray().Count ?? 0;
                var slotCount = workbench.LastPlan?["slots"]?.AsArray().Count ?? 0;
                PlanStatus.Text = $"plan {planSchema} · {PlanList.Items.Count} 步 · {moduleCount} 模块 · {slotCount} 槽位 · L0 通过 · md {metaDigest[..Math.Min(12, metaDigest.Length)]}";
            }
            else
                PlanStatus.Text = $"plan {planSchema} · L0 失败：{validation.Error?.Code} {validation.Error?.Message}";
        }
        else
        {
            PlanStatus.Text = $"plan {planSchema} · 未返回 spec/plan";
        }
        AssembleStatus.Text = $"装配 {workbench.Markdown.Length} 字符；未导出" +
            (workbench.LastUncited.Count > 0 ? $" · 未定位 claim {workbench.LastUncited.Count} 条" : "");
        // 资产回库 provenance：随本次装配的 plan/结果摘要与 sidecar 一起落盘（不再只在状态栏）。
        if (_assembleInputs.Count > 0)
        {
            var (prov, labels) = WorkbenchPlanText.ProvenanceFor(_assembleInputs, _assetProvenance);
            if (prov.Count > 0 && workbench.LastPlan is not null)
            {
                workbench.LastPlan["asset_provenance"] = prov.DeepClone();
                try
                {
                    AtomicFile.WriteAllText(Path.Combine(HomePaths.DataHome(), "workbench-provenance.json"),
                        prov.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
                    AssembleStatus.Text += " · provenance " + string.Join("; ", labels);
                }
                catch (Exception ex)
                {
                    AssembleStatus.Text += " · provenance 写盘失败，未保存到 workbench-provenance.json：" + ex.GetType().Name;
                }
            }
        }
    }

    /// <summary>资产回库到装配链：选一个已签名资产，把正文填进指定槽位，下次装配使用。</summary>
    private async void OnAssetToSlot(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { AssembleStatus.Text = _svc.Error ?? "core 未加载"; return; }
            var assets = NFStudio.App.Core.AssetLibrary.List(HomePaths.DataHome());
            if (assets.Count == 0) { AssembleStatus.Text = "资产库为空：先到 IADE 页导出资产"; return; }
            var list = new ListView { Height = 200 };
            foreach (var entry in assets)
                list.Items.Add(entry.Name + " · " + entry.Id + " · " + entry.Digest[..Math.Min(8, entry.Digest.Length)]);
            list.SelectedIndex = 0;
            var slotBox = new TextBox { Header = "槽位 id", PlaceholderText = "SLT-01" };
            var panel = new StackPanel { Spacing = 8 };
            panel.Children.Add(new TextBlock { Text = "把签名资产正文填入装配槽位（下次装配生效）；资产会先经核心验签。", TextWrapping = TextWrapping.Wrap });
            panel.Children.Add(list);
            panel.Children.Add(slotBox);
            var dialog = new ContentDialog
            {
                Title = "资产入槽",
                Content = panel,
                PrimaryButtonText = "入槽",
                CloseButtonText = "取消",
                XamlRoot = XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var index = list.SelectedIndex;
            if (index < 0 || index >= assets.Count) return;
            var slot = slotBox.Text.Trim();
            if (slot.Length == 0) { AssembleStatus.Text = "先填槽位 id"; return; }
            var chosen = assets[index];
            var verified = _svc.IadeWorkspace.Require().VerifyAsset(chosen.ManifestPath);
            if (!verified.Ok) { AssembleStatus.Text = "资产校验失败：" + verified.Error?.Code + " " + verified.Error?.Message; return; }
            var content = NFStudio.App.Core.AssetLibrary.ReadContent(chosen);
            if (string.IsNullOrWhiteSpace(content)) { AssembleStatus.Text = "资产正文为空"; return; }
            _assembleInputs[slot] = content;
            _assetProvenance[slot] = chosen.Id + " · sha256:" + chosen.Digest[..Math.Min(12, chosen.Digest.Length)];
            AssembleStatus.Text = $"资产 {chosen.Id} 已入槽 {slot}（{content.Length} 字符）；点装配生效";
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnAssetToSlot"); }
    }

    private void OnValidateL1(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AssembleStatus.Text = _svc.Error ?? "core 未加载"; return; }
        var plan = _svc.Workbench?.LastPlan;
        var spec = _svc.Workbench?.LastSpec;
        if (plan is null || spec is null) { AssembleStatus.Text = "先装配生成 plan/spec，再跑 L1"; return; }
        var response = _svc.Production.Require().Validate(_svc.Workbench.Require().Markdown, spec, plan, "L1");
        if (response.Ok)
        {
            var count = response.Result?["summary"]?["error"]?.GetValue<int>() ?? 0;
            AssembleStatus.Text = "L1 校验通过（error " + count + "）";
        }
        else
        {
            AssembleStatus.Text = "L1 失败：" + (response.Error?.Code ?? "N/A") + " " + (response.Error?.Message ?? "见 result.issues");
        }
    }

    private void OnRunCheckpoint(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { AssembleStatus.Text = _svc.Error ?? "core 未加载"; return; }
        var plan = _svc.Workbench?.LastPlan;
        if (plan is null) { AssembleStatus.Text = "先装配生成 plan/2"; return; }
        if (plan["schema"]?.GetValue<string>() != "nf-assembly-plan/2") { AssembleStatus.Text = "当前不是 plan/2"; return; }
        var runDir = Path.Combine(HomePaths.DataHome(), "runs", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        var response = _svc.Production.Require().RunAssemble(plan, runDir);
        if (!response.Ok) { AssembleStatus.Text = "检查点失败：" + response.Error?.Code + " " + response.Error?.Message; return; }
        _lastRunDir = runDir;
        SaveSession();
        var status = response.Result?["status"]?.GetValue<string>() ?? "?";
        var next = response.Result?["next"]?.GetValue<string>() ?? "";
        AssembleStatus.Text = $"检查点 {status} · {runDir}" + (string.IsNullOrEmpty(next) ? "" : " · next " + next);
    }

    private void OnResumeCheckpoint(object sender, RoutedEventArgs e)
    {
        if (_lastRunDir is null) { AssembleStatus.Text = "先运行检查点"; return; }
        var response = _svc.Production.Require().ResumeAssemble(_lastRunDir);
        AssembleStatus.Text = response.Ok
            ? "检查点恢复：" + (response.Result?["status"]?.GetValue<string>() ?? "?") + " · " + _lastRunDir
            : "恢复失败：" + response.Error?.Code + " " + response.Error?.Message;
    }

    private void OnRollbackCheckpoint(object sender, RoutedEventArgs e)
    {
        if (_lastRunDir is null) { AssembleStatus.Text = "先运行检查点"; return; }
        var response = _svc.Production.Require().RollbackAssemble(_lastRunDir);
        AssembleStatus.Text = response.Ok
            ? "检查点回滚：" + (response.Result?["status"]?.GetValue<string>() ?? "?") + " · " + _lastRunDir
            : "回滚失败：" + response.Error?.Code + " " + response.Error?.Message;
    }

    private void OnExportResult(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var workbench = _svc.Workbench!;
        if (string.IsNullOrWhiteSpace(workbench.Markdown)) { AssembleStatus.Text = "先装配"; return; }
        var format = (ExportFormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "md";
        var stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss");
        var outDir = Path.Combine(HomePaths.DataHome(), "exports", stamp);
        Directory.CreateDirectory(outDir);
        if (!workbench.Export(outDir, format))
        {
            AssembleStatus.Text = workbench.Error ?? "导出失败";
            return;
        }
        AssembleStatus.Text = $"已导出 {format}：" + outDir;
        _artifacts.RemoveAll(a => a["id"]?.GetValue<string>() == "result-export");
        var resultPath = Directory.EnumerateFiles(outDir, "*", SearchOption.TopDirectoryOnly).FirstOrDefault();
        if (resultPath is not null)
        {
            var digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(resultPath))).ToLowerInvariant();
            _artifacts.Add(new JsonObject
            {
                ["id"] = "result-export", ["type"] = "artifact", ["label"] = Path.GetFileName(resultPath),
                ["digest"] = digest, ["ref"] = resultPath
            });
            RefreshFormalModule();
        }
    }

}
