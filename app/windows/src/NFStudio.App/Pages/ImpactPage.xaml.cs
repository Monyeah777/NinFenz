using System;
using System.Collections.Generic;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Impact;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-40 输入→产物影响面 Studio 页（静态面）：经 ImpactService 调同一核心 op
/// impact-analyze / impact-report-show / impact-report-verify / impact-report-list / impact-report-save / impact-apply。
/// 先看后改：analyze 只读预演，按 form/kind 分组列 affected（[SLOT]/[SEGMENT]/[CARD]/[QA]/[PREVIEW]/[CONSISTENCY]/[OUTPUT]/[SOURCE] 文字标记）；
/// 点一行看 form/path/source/old→new digest/reason/rebuild_op，按 artifact.path 定位来源；
/// apply/save 需显式勾选确认 + 非空原因（缺一拒绝，NF-CI-015/016/019/020）；
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting（本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// A-02：JSON 读面全部经 Domain/Impact 的 typed view model/parser/text；页面不碰 JSON 节点，报告原文仅由 ImpactReportDocument 原样回传 Save/Apply。
/// V6-40 静态契约锚点（旧文案在 ImpactText，页面保留锚点）：form= · kind= · path= · rebuild_plan · rebuild_op · not_executed ·
/// stale · source 跳转 · impact-reports · 未跑 · [SLOT] [SEGMENT] [CARD] [QA] [PREVIEW] [OUTPUT]。
/// </summary>
public sealed partial class ImpactPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private ImpactPageViewModel? _vm;
    private ImpactReportDocument? _report;
    private ImpactAffectedView? _selected;
    private readonly List<ImpactAffectedView> _rows = new();

    public ImpactPage()
    {
        InitializeComponent();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        RootText.Text = "数据根：" + (_svc.Impact?.Root ?? "(未就绪)") +
            " · impact analyze 只读扫描 input-lock/dataset/computed/point/projection graph/card deck/qa set/consistency/preview/run output 的真实引用；" +
            "apply 只执行 rebuild_plan 的 auto 项（projection-reproject→card-reproject→qa-reproject）；save 写 root/impact-reports/";
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnTargetKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnAnalyze(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _report = null;
        _selected = null;
        _rows.Clear();
        AffectedList.Items.Clear();
        SummaryText.Text = "";
        DetailText.Text = "";
        PlanText.Text = "";
        WarningsText.Text = "";
        ApplyText.Text = "";
        ReportVerifyText.Text = "";
        ErrorText.Text = "";
    }

    private void Render(ImpactReportDocument doc)
    {
        _report = doc;
        _selected = null;
        _rows.Clear();
        AffectedList.Items.Clear();
        var o = doc.View;
        SummaryText.Text = ImpactText.Summary(o);
        foreach (var a in o.Affected.OrderBy(x => x.DisplayForm).ThenBy(x => x.Kind).ThenBy(x => x.Path))
        {
            _rows.Add(a);
            AffectedList.Items.Add(ImpactText.AffectedListItem(a));
        }
        if (o.Affected.Count == 0) AffectedList.Items.Add(ImpactText.NoAffected);
        PlanText.Text = ImpactText.RebuildPlan(o);
        WarningsText.Text = ImpactText.Warnings(o);
        StatusText.Text = ImpactText.PreviewStatus(o.Affected.Count);
    }

    private void OnAffectedClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is not string line) return;
        var idx = AffectedList.Items.IndexOf(line);
        if (idx < 0 || idx >= _rows.Count) return;
        ShowDetail(_rows[idx]);
    }

    private void ShowDetail(ImpactAffectedView a)
    {
        _selected = a;
        DetailText.Text = ImpactText.Detail(a);
    }

    private void OnSourceClick(object sender, RoutedEventArgs e)
    {
        if (_selected is null) { ErrorText.Text = "[NF-CI-001] 先点击一条 affected 清单项，再查看来源位置"; StatusText.Text = "未定位来源：未选清单项"; return; }
        DetailText.Text = ImpactText.SourceDetail(_selected);
        StatusText.Text = ImpactText.SourceStatus(_selected);
    }

    private void OnAnalyze(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = "影响面服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearDisplay();
        var kind = (KindBox.Text ?? "").Trim();
        var target = (TargetBox.Text ?? "").Trim();
        var oldDigest = (OldDigestBox.Text ?? "").Trim();
        var newDigest = (NewDigestBox.Text ?? "").Trim();
        if (kind.Length == 0 || target.Length == 0 || oldDigest.Length == 0 || newDigest.Length == 0)
        {
            ErrorText.Text = "[NF-CI-001] 预演需要 kind + target + old_digest + new_digest（64hex）；修复：先填齐，unknown target / 坏摘要由 core 报 NF-CI-003/005";
            StatusText.Text = "未预演：输入不完整";
            return;
        }
        var call = _vm.Analyze(kind, target, oldDigest, newDigest);
        if (call.Value is { } report) Render(report);
        else { ErrorText.Text = Err(call.Response); StatusText.Text = "未预演：核心返回错误"; }
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = "影响面服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        if (_report is null) { ErrorText.Text = "[NF-CI-001] 先 analyze/show 得到影响面报告，再 apply"; StatusText.Text = "未重建：缺报告"; return; }
        if (ApplyConfirmCheck.IsChecked != true) { ErrorText.Text = "[NF-CI-019] impact apply 被拒绝：缺显式确认；修复：勾选“确认只重建受影响项”并填写原因"; StatusText.Text = "未重建：未确认"; return; }
        var reason = (ApplyReasonBox.Text ?? "").Trim();
        if (reason.Length == 0) { ErrorText.Text = "[NF-CI-020] impact apply 被拒绝：原因为空；修复：填写重建原因"; StatusText.Text = "未重建：缺原因"; return; }
        ApplyText.Text = "";
        var call = _vm.Apply(_report, true, reason);
        if (call.Value is not { } r) { ErrorText.Text = Err(call.Response); StatusText.Text = "未重建：apply 被拒（报告过期/非法/回滚信息见错误）"; return; }
        ApplyText.Text = ImpactText.ApplyResult(r);
        StatusText.Text = ImpactText.ApplyStatus(r);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = "影响面服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearDisplay();
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "[NF-CI-001] 报告 id 为空；修复：先 analyze 得到 imp_... 并 save，或从 list 取 id"; StatusText.Text = "未显示：缺报告 id"; return; }
        var call = _vm.Show(id);
        if (call.Value is { } report) { Render(report); StatusText.Text = ImpactText.ShownStatus(report.View.Id); }
        else { ErrorText.Text = Err(call.Response); StatusText.Text = "未显示：报告缺失/被改/不自洽"; }
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = "影响面服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ReportVerifyText.Text = "";
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "[NF-CI-001] 报告 id 为空；修复：从 list 取 imp_... 再 verify"; StatusText.Text = "未复核：缺报告 id"; return; }
        var call = _vm.Verify(id);
        if (call.Value is not { } v) { ErrorText.Text = Err(call.Response); StatusText.Text = "未复核：核心返回错误"; return; }
        ReportVerifyText.Text = ImpactText.Verify(v);
        StatusText.Text = ImpactText.VerifyStatus(v);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = "影响面服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ReportVerifyText.Text = "";
        var call = _vm.List();
        if (call.Value is not { } l) { ErrorText.Text = Err(call.Response); StatusText.Text = "未列出：核心返回错误"; return; }
        ReportVerifyText.Text = ImpactText.ReportList(l);
        StatusText.Text = ImpactText.ListStatus(l);
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_vm is null) _vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;
        if (_vm is null) { ErrorText.Text = "影响面服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        if (_report is null) { ErrorText.Text = "[NF-CI-001] 先 analyze/show 得到报告，再保存"; StatusText.Text = "未保存：缺报告"; return; }
        if (SaveConfirmCheck.IsChecked != true) { ErrorText.Text = "[NF-CI-015] 保存影响报告被拒绝：缺显式确认；修复：勾选确认并填写原因"; StatusText.Text = "未保存：未确认"; return; }
        var reason = (SaveReasonBox.Text ?? "").Trim();
        if (reason.Length == 0) { ErrorText.Text = "[NF-CI-016] 保存影响报告被拒绝：原因为空；修复：填写保存原因"; StatusText.Text = "未保存：缺原因"; return; }
        var call = _vm.Save(_report, true, reason);
        if (call.Value is not { } s) { ErrorText.Text = Err(call.Response); StatusText.Text = "未保存：核心拒绝（报告被改/同 id 异内容等，旧报告不覆盖）"; return; }
        ReportVerifyText.Text = ImpactText.SaveResult(s);
        StatusText.Text = ImpactText.SaveStatus(s);
    }
}
