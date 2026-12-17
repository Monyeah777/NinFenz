using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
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
/// 本机 WinUI 构建 / UI smoke / 读屏实测未跑，方案 §10 如实登记。
/// </summary>
public sealed partial class FormPreviewPage : Page
{
    private JsonObject? _preview;
    private bool _fromRoot;
    private string _kind = "projection_graph";
    private string _artifactId = "";

    public FormPreviewPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static bool B(JsonNode? n) =>
        n is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根");

    private void Clear()
    {
        ErrorText.Text = "";
        VerifyResultText.Text = "";
        SourceResultText.Text = "";
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.FormPreviews?.Root ?? "(未就绪)") +
            " · artifact 从 projections/card-decks/qa-sets 读；来源回源读 point-units/computed-numbers；全部只读不写盘（parity 导出只在系统临时目录，结束清理）";
        if (KindBox.SelectedIndex < 0) KindBox.SelectedIndex = 0;
        if (FormatBox.SelectedIndex < 0) FormatBox.SelectedIndex = 0;
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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

    private void Handle(CoreResponse res)
    {
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "预览未生成（只读操作失败，未写盘）";
            return;
        }
        _preview = o;
        ErrorText.Text = "";
        Display(o);
    }

    private void OnLoad(object sender, RoutedEventArgs e)
    {
        if (AppServices.FormPreviews is null) { ErrorText.Text = "形态专用预览服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        Clear();
        var id = (ArtifactIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "需要 artifact id（projections/card-decks/qa-sets 下真实 id）"; StatusText.Text = "未加载：缺 artifact id"; return; }
        _kind = SelectedKind();
        _artifactId = id;
        _fromRoot = true;
        Handle(AppServices.FormPreviews.ShowArtifact(_kind, id, SelectedFormat(), SelectedCapacity(), null));
    }

    private void OnLoadFile(object sender, RoutedEventArgs e)
    {
        if (AppServices.FormPreviews is null) { ErrorText.Text = "形态专用预览服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        Clear();
        var path = (FilePathBox.Text ?? "").Trim();
        if (path.Length == 0) { ErrorText.Text = "需要内联 artifact JSON 文件路径"; StatusText.Text = "未加载：缺文件路径"; return; }
        try
        {
            var text = File.ReadAllText(path);
            if (JsonNode.Parse(text) is not JsonObject art) { ErrorText.Text = "[NF-PRV-005] 文件不是 JSON object；修复：给 nf-projection-graph/1 或 nf-card-deck/1 或 nf-qa-set/1"; return; }
            _fromRoot = false;
            _artifactId = "";
            // 形态由 artifact.schema 推断（projection_graph→长文 blocks、card_deck→卡片 pages、qa_set→问答 list）；C# 不另造正文/视图。
            Handle(AppServices.FormPreviews.BuildArtifact(art, SelectedFormat(), SelectedCapacity(), null));
        }
        catch (Exception ex)
        {
            ErrorText.Text = "[NF-PRV-001] 读/解析 artifact 文件失败：" + ex.Message + " · 修复：检查路径与 JSON 语法（UTF-8、无 BOM）";
            StatusText.Text = "未加载：文件读取失败";
        }
    }

    private static string StatusLabel(string st) => st switch
    {
        "confirmed" => "已确认",
        "needs_review" => "待复核",
        "deleted" => "已删除（不进导出）",
        _ => "待确认",
    };

    private static string Anchors(JsonObject it)
    {
        var list = new List<string>();
        if (it["source_links"] is JsonArray arr)
        {
            foreach (var l in arr)
            {
                if (l is JsonObject lo) list.Add(S(lo["anchor"]) + (S(lo["citation"]).Length > 0 ? "[" + S(lo["citation"]) + "]" : ""));
            }
        }
        return list.Count == 0 ? "(无来源锚点)" : string.Join(",", list);
    }

    private void Display(JsonObject p)
    {
        var v = p["view"] as JsonObject ?? new JsonObject();
        var ep = p["export_parity"] as JsonObject ?? new JsonObject();
        var kind = S(v["kind"]);
        var aligned = B(ep["aligned"]);
        DigestText.Text = "preview id=" + S(p["id"]) + " · preview_digest=" + S(p["preview_digest"]) + " · preview_html_digest=" + S(p["preview_html_digest"]) +
            " · form=" + S(p["form_id"]) + "@" + S(p["form_version"]) + " · view=" + kind + " · items=" + S(v["item_count"]) +
            " · pages=" + (p["pages"] is JsonArray pa ? pa.Count.ToString() : "0") + (kind == "pages" ? " · page_capacity=" + S(v["page_capacity"]) + " · page_count=" + S(v["page_count"]) : "") +
            " · empty=" + (B(v["empty"]) ? "true" : "false");
        var parity = "export_parity: aligned=" + (aligned ? "true" : "false") + " · format=" + S(ep["format"]) +
            " · preview_text_digest=" + S(ep["preview_text_digest"]) + " · expected_text_digest=" + S(ep["expected_text_digest"]) +
            " · export_digest=" + S(ep["export_digest"]);
        if (!aligned && ep["mismatch"] is JsonObject mm)
        {
            var fd = mm["first_diff"] as JsonObject ?? new JsonObject();
            parity += "\n未对齐（blocker，不能通过）first_diff at_char=" + S(fd["at_char"]) + " · expected=\"" + S(fd["expected"]) + "\" · actual=\"" + S(fd["actual"]) + "\" → 修 artifact/导出源，不改摘要";
        }
        else if (aligned)
        {
            parity += " · 预览与真实导出可见文本一致（对齐）";
        }
        ParityText.Text = parity;
        var html = S(p["preview_html"]);
        HtmlSummaryText.Text = "preview_html: bytes=" + html.Length + " · 静态 HTML（lang=zh-CN，<title>，<main id=\"preview-content\">，来源区 <section id=\"sources\">）· 无 script 元素=" + (!html.Contains("<script")) +
            " · 卡片分页导航=" + html.Contains("id=\"page-nav\"") + " · 问答列表=" + html.Contains("class=\"qa-list\"") + " · 来源锚点块=" + html.Contains("id=\"source-");

        var items = p["items"] as JsonArray ?? new JsonArray();
        var pages = p["pages"] as JsonArray ?? new JsonArray();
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
            foreach (var n in items)
            {
                if (n is not JsonObject it) continue;
                BlockList.Items.Add(new TextBlock
                {
                    TextWrapping = TextWrapping.Wrap,
                    Text = "#" + S(it["ordinal"]) + " [" + S(it["role"]) + "] " + S(it["text"]) + "\n    unit_id=" + S(it["unit_id"]) + " · path=" + S(it["path"]) + " · 来源=" + Anchors(it),
                });
            }
        }
        else if (kind == "pages")
        {
            CardsPanel.Visibility = Visibility.Visible;
            foreach (var n in pages)
            {
                if (n is not JsonObject pg) continue;
                var pi = S(pg["page_index"]);
                var btn = new Button { Content = "第 " + S(pg["page_number"]) + " 页", Tag = "page-" + pi, TabIndex = 11 };
                AutomationProperties.SetName(btn, "跳到第 " + S(pg["page_number"]) + " 页，共 " + S(pg["page_count"]) + " 页");
                btn.Click += OnPageNavClick;
                PageNavPanel.Children.Add(btn);
                var sb = new System.Text.StringBuilder();
                sb.Append(S(pg["title"])).Append(" · page_index=").Append(pi).Append(" · item_count=").Append(S(pg["item_count"]));
                if (pg["items"] is JsonArray cards)
                {
                    foreach (var cn in cards)
                    {
                        if (cn is not JsonObject c) continue;
                        sb.Append("\n  · [").Append(S(c["role"])).Append("] ").Append(S(c["title"])).Append(" — ").Append(S(c["text"])).Append("\n      来源=").Append(Anchors(c));
                    }
                }
                PageList.Items.Add(new TextBlock { TextWrapping = TextWrapping.Wrap, Text = sb.ToString() });
            }
            StatusText.Text = "已加载卡片专用预览：pages 分页 · 每张卡恰好一页一次 · page_capacity=" + S(v["page_capacity"]) + " · page_count=" + S(v["page_count"]);
        }
        else if (kind == "list")
        {
            QaPanel.Visibility = Visibility.Visible;
            foreach (var n in items)
            {
                if (n is not JsonObject it) continue;
                QaList.Items.Add(new TextBlock
                {
                    TextWrapping = TextWrapping.Wrap,
                    Text = "[" + StatusLabel(S(it["status"])) + " · resolved=" + (B(it["resolved"]) ? "true" : "false") + " · included=" + (B(it["included"]) ? "true" : "false") + "] " + S(it["question"]) +
                        "\n    答：" + S(it["answer"]) + "\n    来源=" + Anchors(it),
                });
            }
            StatusText.Text = "已加载问答专用预览：list 问答列表 · status/resolved 文字化 · deleted 不进导出";
        }
        else
        {
            StatusText.Text = "已加载预览：view.kind=" + kind + "（未知视图，仅显示摘要）";
        }
        if (kind == "blocks") StatusText.Text = "已加载长文专用预览：blocks 分块（标题/导语/小节/段落/来源，按形态顺序）· 不是卡片或问答";
        if (!aligned) StatusText.Text += " · aligned=false：预览未与导出一致（blocker）";

        SourceList.Items.Clear();
        if (p["source_links"] is JsonArray links)
        {
            foreach (var ln in links)
            {
                if (ln is not JsonObject l) continue;
                var anchor = S(l["anchor"]);
                var li = new ListViewItem
                {
                    Tag = anchor,
                    Content = "[" + anchor + "] " + S(l["kind"]) + "/" + S(l["ref"]) + " · state=" + S(l["state"]) + " · citation=" + S(l["citation"]) + " · " + S(l["label"]),
                };
                AutomationProperties.SetName(li, "来源锚点 " + anchor + "：" + S(l["kind"]) + " " + S(l["ref"]) + " 状态 " + S(l["state"]));
                SourceList.Items.Add(li);
            }
            if (SourceAnchorBox.Text is null or "")
            {
                foreach (var ln in links) { if (ln is JsonObject l0) { SourceAnchorBox.Text = S(l0["anchor"]); break; } }
            }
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
        if (AppServices.FormPreviews is null) { ErrorText.Text = "形态专用预览服务未就绪"; return; }
        if (_preview is null) { ErrorText.Text = "[NF-PRV-001] 先加载预览，再按来源锚点回源"; return; }
        Clear();
        var anchor = (SourceAnchorBox.Text ?? "").Trim();
        if (anchor.Length == 0) { ErrorText.Text = "[NF-PRV-024] 需要 anchor（src_NNNN）"; return; }
        var res = AppServices.FormPreviews.Source(_preview, null, anchor);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); return; }
        var sb = new System.Text.StringBuilder();
        sb.Append("回源解析 preview=").Append(S(o["preview_id"])).Append(" · anchor=").Append(S(o["anchor"])).Append(" · resolved=").Append(B(o["resolved"]) ? "true" : "false");
        if (o["links"] is JsonArray links)
        {
            foreach (var ln in links)
            {
                if (ln is not JsonObject l) continue;
                sb.Append("\n  [").Append(S(l["anchor"])).Append("] kind=").Append(S(l["kind"])).Append(" ref=").Append(S(l["ref"])).Append(" v").Append(S(l["version"]))
                  .Append(" state=").Append(S(l["state"])).Append("\n      path=").Append(S(l["path"])).Append(" · locator=").Append(S(l["locator"]))
                  .Append("\n      digest=").Append(S(l["digest"])).Append(" · current_digest=").Append(S(l["current_digest"]))
                  .Append("\n      excerpt=").Append(S(l["excerpt"]));
                if (!B(l["resolved"])) sb.Append("\n      ! 未解析（缺失/过期不造假链接）");
            }
        }
        if (o["issues"] is JsonArray issues)
        {
            foreach (var iv in issues)
            {
                if (iv is JsonObject i) sb.Append("\n  ! [").Append(S(i["code"])).Append("] ").Append(S(i["path"])).Append(": ").Append(S(i["message"])).Append(" → 修：").Append(S(i["fix"]));
            }
        }
        SourceResultText.Text = sb.ToString();
        StatusText.Text = "回源完成：anchor=" + S(o["anchor"]) + " · resolved=" + (B(o["resolved"]) ? "true" : "false");
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.FormPreviews is null) { ErrorText.Text = "形态专用预览服务未就绪"; return; }
        if (_preview is null) { ErrorText.Text = "[NF-PRV-001] 先加载预览，再复核"; return; }
        Clear();
        var res = _fromRoot && _artifactId.Length > 0
            ? AppServices.FormPreviews.Verify(_preview, _kind, _artifactId)
            : AppServices.FormPreviews.Verify(_preview);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); return; }
        var ep = o["export_parity"] as JsonObject ?? new JsonObject();
        var sb = new System.Text.StringBuilder();
        sb.Append("复核：valid=").Append(B(o["valid"]) ? "true" : "false").Append(" · stale=").Append(B(o["stale"]) ? "true" : "false")
          .Append(" · freshness_checked=").Append(B(o["freshness_checked"]) ? "true" : "false")
          .Append("\n  preview_digest matches=").Append(B(o["preview_digest_matches"]) ? "true" : "false")
          .Append(" · preview_html_digest matches=").Append(B(o["preview_html_digest_matches"]) ? "true" : "false")
          .Append(" · id matches=").Append(B(o["id_matches"]) ? "true" : "false")
          .Append("\n  export parity: aligned=").Append(B(ep["aligned"]) ? "true" : "false")
          .Append(" · digests_match=").Append(B(ep["digests_match"]) ? "true" : "false")
          .Append(" · recorded_aligned=").Append(B(ep["recorded_aligned"]) ? "true" : "false")
          .Append("\n  current_artifact_digest=").Append(S(o["current_artifact_digest"]))
          .Append(" · current_preview_digest=").Append(S(o["current_preview_digest"]))
          .Append(" · current_matches=").Append(S(o["current_matches"]));
        if (o["issues"] is JsonArray issues)
        {
            foreach (var iv in issues)
            {
                if (iv is JsonObject i) sb.Append("\n  ! [").Append(S(i["severity"])).Append(" ").Append(S(i["code"])).Append("] ").Append(S(i["path"])).Append(": ").Append(S(i["message"])).Append(" → 修：").Append(S(i["fix"]));
            }
        }
        VerifyResultText.Text = sb.ToString();
        StatusText.Text = "复核完成：valid=" + (B(o["valid"]) ? "true" : "false") + (B(o["valid"]) ? "（当前稿与导出一致）" : "（不能通过：按 issues 修）");
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Enter) return;
        if (ArtifactIdBox.FocusState != FocusState.Unfocused) { OnLoad(sender, new RoutedEventArgs()); e.Handled = true; }
        else if (FilePathBox.FocusState != FocusState.Unfocused) { OnLoadFile(sender, new RoutedEventArgs()); e.Handled = true; }
    }
}
