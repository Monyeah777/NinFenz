using System;
using System.IO;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.FormPreview;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-37 形态专用预览 Studio 页（静态面）：经 FormPreviewService 调同一 core op
/// preview-build / preview-show / preview-verify / preview-source（全只读、免 consent）。
/// 长文=分块 blocks（标题/导语/小节/段落/来源），卡片=分页 pages（page_capacity 分页 + 页导航 + 封面/一卡一点/来源脚注），
/// 问答=列表 list（问题/答案/status/resolved 文字状态；deleted 标已删除不进导出）；三形态分别展示，不用长文页冒充卡片/问答。
/// parity aligned/mismatch 文字化 + digest；来源锚点 → preview-source 回源（fresh/stale/missing 不造假链接）；
/// preview-verify 复核 digest/html/parity/stale。键盘 AccessKey/Tab/Enter + 读屏 AutomationProperties.Name/LiveSetting。
/// A-02：读/展示/操作路径全部经 Domain/FormPreview 的 typed view model；页面不碰 JSON 节点。
/// 本机 WinUI 构建 / UI smoke / 读屏实测未跑，方案 §10 如实登记。
/// </summary>
public sealed partial class FormPreviewPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private FormPreviewPageViewModel? _vm;
    private FormPreviewDocument? _preview;
    private bool _fromRoot;
    private string _kind = "projection_graph";
    private string _artifactId = "";

    public FormPreviewPage()
    {
        InitializeComponent();
    }

    private FormPreviewPageViewModel? Vm
    {
        get
        {
            if (_vm is null)
            {
                var service = _svc.FormPreviews;
                if (service is not null) _vm = new FormPreviewPageViewModel(service);
            }
            return _vm;
        }
    }

    private void Clear()
    {
        ErrorText.Text = "";
        VerifyResultText.Text = "";
        SourceResultText.Text = "";
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        _vm = null;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.FormPreviews?.Root ?? "(未就绪)") +
            " · artifact 从 projections/card-decks/qa-sets 读；来源回源读 point-units/computed-numbers；全部只读不写盘（parity 导出只在系统临时目录，结束清理）";
        if (KindBox.SelectedIndex < 0) KindBox.SelectedIndex = 0;
        if (FormatBox.SelectedIndex < 0) FormatBox.SelectedIndex = 0;
    }

    private string SelectedKind()
    {
        if (KindBox.SelectedItem is ComboBoxItem it && it.Tag is string tag && !string.IsNullOrWhiteSpace(tag)) return tag;
        return "projection_graph";
    }

    private string SelectedFormat()
    {
        if (FormatBox.SelectedItem is ComboBoxItem it) return (it.Content?.ToString() ?? "md").Trim();
        return "md";
    }

    private int? SelectedCapacity()
    {
        var t = (CapacityBox.Text ?? "").Trim();
        if (t.Length == 0) return null;
        return int.TryParse(t, out var c) ? c : -1; // 非法值交给 core NF-PRV-010 报错
    }

    private void Handle(FormPreviewCall<FormPreviewDocument> call)
    {
        if (call.Value is not { } document)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "预览未生成（只读操作失败，未写盘）";
            return;
        }
        _preview = document;
        ErrorText.Text = "";
        Display(document.View);
    }

    private void OnLoad(object sender, RoutedEventArgs e)
    {
        if (_svc.FormPreviews is null || Vm is not { } vm) { ErrorText.Text = "形态专用预览服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        Clear();
        var id = (ArtifactIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "需要 artifact id（projections/card-decks/qa-sets 下真实 id）"; StatusText.Text = "未加载：缺 artifact id"; return; }
        _kind = SelectedKind();
        _artifactId = id;
        _fromRoot = true;
        Handle(vm.ShowArtifact(_kind, id, SelectedFormat(), SelectedCapacity()));
    }

    private void OnLoadFile(object sender, RoutedEventArgs e)
    {
        if (_svc.FormPreviews is null || Vm is not { } vm) { ErrorText.Text = "形态专用预览服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        Clear();
        var path = (FilePathBox.Text ?? "").Trim();
        if (path.Length == 0) { ErrorText.Text = "需要内联 artifact JSON 文件路径"; StatusText.Text = "未加载：缺文件路径"; return; }
        try
        {
            var text = File.ReadAllText(path);
            var call = vm.BuildFromText(text, SelectedFormat(), SelectedCapacity());
            if (call is null) { ErrorText.Text = "[NF-PRV-005] 文件不是 JSON object；修复：给 nf-projection-graph/1 或 nf-card-deck/1 或 nf-qa-set/1"; return; }
            _fromRoot = false;
            _artifactId = "";
            // 形态由 artifact.schema 推断（projection_graph→长文 blocks、card_deck→卡片 pages、qa_set→问答 list）；C# 不另造正文/视图。
            Handle(call);
        }
        catch (Exception ex)
        {
            ErrorText.Text = "[NF-PRV-001] 读/解析 artifact 文件失败：" + ex.Message + " · 修复：检查路径与 JSON 语法（UTF-8、无 BOM）";
            StatusText.Text = "未加载：文件读取失败";
        }
    }

    private void Display(FormPreviewView p)
    {
        var v = p.View;
        var ep = p.ExportParity;
        var kind = v.Kind;
        var aligned = ep.Aligned;
        RenderSummary(p, v, ep, kind, aligned);
        RenderItems(p, v, kind, aligned);
        RenderSources(p);
    }

    private void RenderSummary(FormPreviewView p, FormPreviewKindView v, FormPreviewParityView ep, string kind, bool aligned)
    {
        DigestText.Text = FormPreviewText.DigestLine(p, v, kind);
        ParityText.Text = FormPreviewText.ParityLine(ep, aligned);
        HtmlSummaryText.Text = FormPreviewText.HtmlSummaryLine(p);
    }

    private void RenderItems(FormPreviewView p, FormPreviewKindView v, string kind, bool aligned)
    {
        var items = p.Items;
        var pages = p.Pages;
        LongformPanel.Visibility = Visibility.Collapsed;
        CardsPanel.Visibility = Visibility.Collapsed;
        QaPanel.Visibility = Visibility.Collapsed;
        BlockList.Items.Clear();
        PageList.Items.Clear();
        PageNavPanel.Children.Clear();
        QaList.Items.Clear();
        if (kind == "blocks")
        {
            LongformPanel.Visibility = Visibility.Visible;
            foreach (var it in items)
            {
                BlockList.Items.Add(new TextBlock
                {
                    TextWrapping = TextWrapping.Wrap,
                    Text = FormPreviewText.BlockLine(it),
                });
            }
        }
        else if (kind == "pages")
        {
            CardsPanel.Visibility = Visibility.Visible;
            var pageNavIndex = 0;
            foreach (var pg in pages)
            {
                var btn = new Button { Content = FormPreviewText.PageButtonContent(pg), Tag = FormPreviewText.PageButtonTag(pg), TabIndex = 15 + pageNavIndex++ };
                AutomationProperties.SetName(btn, FormPreviewText.PageButtonAutomationName(pg));
                btn.Click += OnPageNavClick;
                PageNavPanel.Children.Add(btn);
                PageList.Items.Add(new TextBlock { TextWrapping = TextWrapping.Wrap, Text = FormPreviewText.PageBody(pg) });
            }
            StatusText.Text = FormPreviewText.CardsStatus(v);
        }
        else if (kind == "list")
        {
            QaPanel.Visibility = Visibility.Visible;
            foreach (var it in items)
            {
                QaList.Items.Add(new TextBlock
                {
                    TextWrapping = TextWrapping.Wrap,
                    Text = FormPreviewText.QaLine(it),
                });
            }
            StatusText.Text = FormPreviewText.QaStatus();
        }
        else
        {
            StatusText.Text = FormPreviewText.UnknownStatus(kind);
        }
        if (kind == "blocks") StatusText.Text = FormPreviewText.BlocksStatus();
        if (!aligned) StatusText.Text += FormPreviewText.NotAlignedSuffix();
    }

    private void RenderSources(FormPreviewView p)
    {
        SourceList.Items.Clear();
        var links = p.SourceLinks;
        foreach (var l in links)
        {
            var anchor = l.Anchor;
            var li = new ListViewItem
            {
                Tag = anchor,
                Content = FormPreviewText.SourceItemContent(l),
            };
            AutomationProperties.SetName(li, FormPreviewText.SourceItemAutomationName(l));
            SourceList.Items.Add(li);
        }
        if (SourceAnchorBox.Text is null or "")
        {
            foreach (var l in links) { SourceAnchorBox.Text = l.Anchor; break; }
        }
    }

    private void OnPageNavClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button b && b.Tag is string tag)
        {
            StatusText.Text = "卡片分页导航：" + tag + "（分页内容见页面下方分页列表；页内卡片各有来源锚点，可用 preview-source 回源）";
        }
    }

    private void OnSourceSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (SourceList.SelectedItem is ListViewItem it && it.Tag is string tag) SourceAnchorBox.Text = tag;
    }

    private void OnSourceKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnResolveSource(sender, new RoutedEventArgs()); e.Handled = true; }
    }

    private void OnResolveSource(object sender, RoutedEventArgs e)
    {
        if (_svc.FormPreviews is null || Vm is not { } vm) { ErrorText.Text = "形态专用预览服务未就绪"; return; }
        if (_preview is null) { ErrorText.Text = "[NF-PRV-001] 先加载预览，再按来源锚点回源"; return; }
        Clear();
        var anchor = (SourceAnchorBox.Text ?? "").Trim();
        if (anchor.Length == 0) { ErrorText.Text = "[NF-PRV-024] 需要 anchor（src_NNNN）"; return; }
        var res = vm.Source(_preview, null, anchor);
        if (res.Value is not { } o) { ErrorText.Text = Err(res.Response); return; }
        SourceResultText.Text = FormPreviewText.SourceResult(o);
        StatusText.Text = FormPreviewText.SourceStatus(o);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.FormPreviews is null || Vm is not { } vm) { ErrorText.Text = "形态专用预览服务未就绪"; return; }
        if (_preview is null) { ErrorText.Text = "[NF-PRV-001] 先加载预览，再复核"; return; }
        Clear();
        var res = _fromRoot && _artifactId.Length > 0
            ? vm.Verify(_preview, _kind, _artifactId)
            : vm.Verify(_preview);
        if (res.Value is not { } o) { ErrorText.Text = Err(res.Response); return; }
        VerifyResultText.Text = FormPreviewText.VerifyResult(o);
        StatusText.Text = FormPreviewText.VerifyStatus(o);
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Enter) return;
        if (ArtifactIdBox.FocusState != FocusState.Unfocused) { OnLoad(sender, new RoutedEventArgs()); e.Handled = true; }
        else if (FilePathBox.FocusState != FocusState.Unfocused) { OnLoadFile(sender, new RoutedEventArgs()); e.Handled = true; }
    }
}
