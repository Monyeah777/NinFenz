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
        RootText.Text = UxText.Format("UxCode_FormPreview_RootTextFormat",
            _svc.FormPreviews?.Root ?? UxText.Get("UxCode_FormPreview_RootNotReady"));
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
            StatusText.Text = UxText.Get("UxCode_FormPreview_PreviewNotGenerated");
            return;
        }
        _preview = document;
        ErrorText.Text = "";
        Display(document.View);
    }

    private void OnLoad(object sender, RoutedEventArgs e)
    {
        if (_svc.FormPreviews is null || Vm is not { } vm) { ErrorText.Text = UxText.Format("UxCode_FormPreview_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_FormPreview_RetryLater")); return; }
        Clear();
        var id = (ArtifactIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_FormPreview_ArtifactIdRequired"); StatusText.Text = UxText.Get("UxCode_FormPreview_NotLoadedMissingArtifactId"); return; }
        _kind = SelectedKind();
        _artifactId = id;
        _fromRoot = true;
        Handle(vm.ShowArtifact(_kind, id, SelectedFormat(), SelectedCapacity()));
    }

    private void OnLoadFile(object sender, RoutedEventArgs e)
    {
        if (_svc.FormPreviews is null || Vm is not { } vm) { ErrorText.Text = UxText.Format("UxCode_FormPreview_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_FormPreview_RetryLater")); return; }
        Clear();
        var path = (FilePathBox.Text ?? "").Trim();
        if (path.Length == 0) { ErrorText.Text = UxText.Get("UxCode_FormPreview_FilePathRequired"); StatusText.Text = UxText.Get("UxCode_FormPreview_NotLoadedMissingFilePath"); return; }
        try
        {
            var text = File.ReadAllText(path);
            var call = vm.BuildFromText(text, SelectedFormat(), SelectedCapacity());
            if (call is null) { ErrorText.Text = UxText.Get("UxCode_FormPreview_FileNotAnObject"); return; }
            _fromRoot = false;
            _artifactId = "";
            // 形态由 artifact.schema 推断（projection_graph→长文 blocks、card_deck→卡片 pages、qa_set→问答 list）；C# 不另造正文/视图。
            Handle(call);
        }
        catch (Exception ex)
        {
            ErrorText.Text = UxText.Format("UxCode_FormPreview_ArtifactReadFailedFormat", ex.Message);
            StatusText.Text = UxText.Get("UxCode_FormPreview_NotLoadedFileReadFailed");
        }
    }

    private void Display(FormPreviewView p)
    {
        // A-04：kind 分发/逐项文案/状态/分页按钮与来源项全部由 Core 的 FormPreviewRenderer 算成 PreviewViewModel。
        var vm = FormPreviewRenderer.Render(p);
        RenderSummary(vm);
        RenderItems(vm);
        RenderSources(vm);
    }

    private void RenderSummary(PreviewViewModel vm)
    {
        DigestText.Text = vm.DigestLine;
        ParityText.Text = vm.ParityLine;
        HtmlSummaryText.Text = vm.HtmlSummaryLine;
    }

    private void RenderItems(PreviewViewModel vm)
    {
        var kind = vm.Kind;
        LongformPanel.Visibility = kind == "blocks" ? Visibility.Visible : Visibility.Collapsed;
        CardsPanel.Visibility = kind == "pages" ? Visibility.Visible : Visibility.Collapsed;
        QaPanel.Visibility = kind == "list" ? Visibility.Visible : Visibility.Collapsed;
        BlockList.Items.Clear();
        PageList.Items.Clear();
        PageNavPanel.Children.Clear();
        QaList.Items.Clear();
        foreach (var line in vm.BlockLines) BlockList.Items.Add(WrapLine(line));
        var pageNavIndex = 0;
        foreach (var button in vm.PageButtons)
        {
            var btn = new Button { Content = button.Content, Tag = button.Tag, TabIndex = 15 + pageNavIndex++ };
            AutomationProperties.SetName(btn, button.AutomationName);
            btn.Click += OnPageNavClick;
            PageNavPanel.Children.Add(btn);
        }
        foreach (var line in vm.PageLines) PageList.Items.Add(WrapLine(line));
        foreach (var line in vm.QaLines) QaList.Items.Add(WrapLine(line));
        StatusText.Text = vm.StatusLine;
    }

    private static TextBlock WrapLine(string text) => new()
    {
        TextWrapping = TextWrapping.Wrap,
        Text = text,
    };

    private void RenderSources(PreviewViewModel vm)
    {
        SourceList.Items.Clear();
        foreach (var item in vm.SourceItems)
        {
            var li = new ListViewItem { Tag = item.Anchor, Content = item.Content };
            AutomationProperties.SetName(li, item.AutomationName);
            SourceList.Items.Add(li);
        }
        if (vm.DefaultAnchor.Length > 0 && SourceAnchorBox.Text is null or "")
            SourceAnchorBox.Text = vm.DefaultAnchor;
    }

    private void OnPageNavClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button b && b.Tag is string tag)
        {
            StatusText.Text = UxText.Format("UxCode_FormPreview_PageNavStatusFormat", tag);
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
        if (_svc.FormPreviews is null || Vm is not { } vm) { ErrorText.Text = UxText.Get("UxCode_FormPreview_ServiceNotReady"); return; }
        if (_preview is null) { ErrorText.Text = UxText.Get("UxCode_FormPreview_LoadBeforeResolve"); return; }
        Clear();
        var anchor = (SourceAnchorBox.Text ?? "").Trim();
        if (anchor.Length == 0) { ErrorText.Text = UxText.Get("UxCode_FormPreview_AnchorRequired"); return; }
        var res = vm.Source(_preview, null, anchor);
        if (res.Value is not { } o) { ErrorText.Text = Err(res.Response); return; }
        SourceResultText.Text = FormPreviewText.SourceResult(o);
        StatusText.Text = FormPreviewText.SourceStatus(o);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.FormPreviews is null || Vm is not { } vm) { ErrorText.Text = UxText.Get("UxCode_FormPreview_ServiceNotReady"); return; }
        if (_preview is null) { ErrorText.Text = UxText.Get("UxCode_FormPreview_LoadBeforeVerify"); return; }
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
