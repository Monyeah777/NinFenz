using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-31 长文→图文卡片 Studio 页：card-rule-list/rule-show、card-list/show/history/diff 只读；card-reproject/tweak/reset 写（需勾选确认）。
/// 卡片序列：封面 cover → 一卡一点 point（title/body 来自 V6-26 point）→ 末尾 sources 来源脚注；每张卡显示 [fresh]/[OUTDATED]/[CHANGED]/[ADDED]/[REMOVED] 文字标记。
/// 选中一张卡显示 rationale（rule/basis/why/rule_id）+ source_refs（source_id/point/version/digest/path）+ tweak/tweak_digest/render_digest/base_digest。
/// 全部经 CardService 调同一 core op（与 CLI/MCP 同 deck_digest/diff_digest）；键盘：列表回车；按钮 AccessKey；读屏 AutomationProperties.Name/LiveSetting；不只颜色。
/// 调用链：CardService（card-show / card-diff / card-reproject / card-tweak / card-reset 等核心 op）。本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class CardPage : Page
{
    private string _deckId = "";
    private string _currentDigest = "";
    private string _previousDigest = "";
    private readonly List<string> _cardIds = new();
    private readonly List<JsonObject> _cards = new();
    private string _selectedCard = "";
    private JsonObject? _lastDiff;

    public CardPage()
    {
        InitializeComponent();
        EmphasisBox.Items.Add("(无)");
        EmphasisBox.Items.Add("strong");
        EmphasisBox.Items.Add("em");
        EmphasisBox.SelectedIndex = 0;
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查 card deck/rule 输入");

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Cards?.Root ?? "(未就绪)") +
            " · 来源：<root>/projections（V6-30 只读）+ <root>/point-units（V6-26 只读）；规则：<root>/card-rules；卡片组：<root>/card-decks；旧版：<root>/card-deck-history";
        RefreshList();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void RefreshList()
    {
        if (AppServices.Cards is null)
        {
            StatusText.Text = "卡片服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        DeckList.Items.Clear();
        var res = AppServices.Cards.List();
        if (res.Result is not JsonObject list)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取卡片组列表失败";
            return;
        }
        foreach (var it in (list["decks"] as JsonArray) ?? new JsonArray())
        {
            if (it is not JsonObject o) continue;
            var id = S(o["id"]);
            var pending = o["pending"] as JsonObject;
            DeckList.Items.Add(id + " · " + S(o["title"]) + " · state=" + S(o["state"]) + " · ready=" + S(o["ready"]) +
                " · cards=" + S(o["card_count"]) + " · pending(changed=" + S(pending?["changed"]) + " added=" + S(pending?["added"]) +
                " removed=" + S(pending?["removed"]) + " unchanged=" + S(pending?["unchanged"]) + ") · digest=" + Short(S(o["deck_digest"])));
        }
        StatusText.Text = "卡片组数：" + S(list["count"]) + "（只读列表；选择后点「加载卡片组」或回车）";
    }

    private void OnRefresh(object sender, RoutedEventArgs e) { RefreshList(); }

    private string IdFromSelection()
    {
        if (!string.IsNullOrWhiteSpace(DeckIdBox.Text)) return DeckIdBox.Text.Trim();
        var line = (DeckList.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length == 0) return "";
        return line.Split(' ')[0];
    }

    private void OnDeckSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = IdFromSelection();
        if (id.Length > 0) DeckIdBox.Text = id;
    }

    private void OnDeckKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadDeck();
    }

    private void OnLoad(object sender, RoutedEventArgs e) => LoadDeck();

    private void OnRule(object sender, RoutedEventArgs e)
    {
        if (AppServices.Cards is null) return;
        var res = AppServices.Cards.RuleShow("one_point_cards");
        if (res.Result is not JsonObject rr)
        {
            ErrorText.Text = Err(res);
            return;
        }
        var rule = rr["rule"] as JsonObject;
        StatusText.Text = "规则 " + S(rr["id"]) + "（builtin=" + S(rr["builtin"]) + "）：order=" + S(rule?["order"]) +
            " · cover=" + S(rule?["cover"]) + " · body=" + S(rule?["body"]) + " · source_footnote=" + S(rule?["source_footnote"]) +
            " · rule_digest=" + Short(S(rr["rule_digest"])) + " · valid=" + S(rr["valid"]);
    }

    private void LoadDeck()
    {
        if (AppServices.Cards is null) return;
        var id = IdFromSelection();
        if (id.Length == 0) { StatusText.Text = "请选择或输入 deck id（deck_...）"; return; }
        var res = AppServices.Cards.Show(id);
        if (res.Result is not JsonObject sh)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "加载卡片组失败";
            return;
        }
        ErrorText.Text = "";
        _deckId = id;
        _currentDigest = S(sh["deck_digest"]);
        DeckIdBox.Text = id;
        _lastDiff = sh["pending"] as JsonObject;
        var deck = sh["deck"] as JsonObject;
        CardList.Items.Clear();
        _cardIds.Clear();
        _cards.Clear();
        foreach (var c in (sh["cards"] as JsonArray) ?? new JsonArray())
        {
            if (c is not JsonObject o) continue;
            var cid = S(o["id"]);
            var state = S(o["state"]);
            var tag = state == "outdated" ? "[OUTDATED]" : (state == "invalid" ? "[INVALID]" : (state == "removed" ? "[REMOVED]" : "[fresh]"));
            var body = S(o["body"]).Replace("\n", " / ");
            var bodyShort = body.Length > 48 ? body.Substring(0, 48) + "…" : body;
            _cardIds.Add(cid);
            _cards.Add(o);
            CardList.Items.Add(tag + " #" + S(o["ordinal"]) + " " + S(o["role"]) + " · " + S(o["title"]) +
                " · " + bodyShort + " · tweaked=" + (o["tweak"] is JsonObject ? "true" : "false"));
        }
        DeckDigestText.Text = "deck_digest=" + _currentDigest + " · state=" + S(sh["state"]) + " · ready=" + S(sh["ready"]) +
            " · rule=" + S(sh["rule_id"]) + " v" + S(sh["rule_version"]) + " digest=" + Short(S(sh["rule_digest"])) +
            " · rule_changed=" + S(sh["rule_changed"]) + " · source_graph=" + S((deck?["source_graph"] as JsonObject)?["id"]) +
            " · source_version_digest=" + Short(S(sh["source_version_digest"])) +
            (sh["historical"]?.GetValue<bool>() == true ? " · historical snapshot" : "");
        var issues = sh["issues"] as JsonArray;
        if (issues is not null && issues.Count > 0)
            ErrorText.Text = string.Join("\n", issues.Select(i => "[" + S(i?["code"]) + "] " + S(i?["path"]) + " " + S(i?["message"]) + " → 修复：" + S(i?["fix"])));
        var ps = sh["pending_summary"] as JsonObject;
        StatusText.Text = "已加载卡片组 " + id + "（" + _cardIds.Count + " 张卡" +
            (S(sh["state"]) == "outdated" ? "；pending changed=" + S(ps?["changed"]) + " added=" + S(ps?["added"]) + " removed=" + S(ps?["removed"]) + " unchanged=" + S(ps?["unchanged"]) : "") +
            "；状态行有文字标记）";
        RenderDiff(_lastDiff);
    }

    private void OnCardSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedCard();

    private void OnCardKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) ShowSelectedCard();
    }

    private void ShowSelectedCard()
    {
        var i = CardList.SelectedIndex;
        if (i < 0 || i >= _cards.Count) return;
        _selectedCard = _cardIds[i];
        var o = _cards[i];
        var ra = o["rationale"] as JsonObject;
        var lines = new List<string>
        {
            "card " + _selectedCard + " · role=" + S(o["role"]) + " · ordinal=" + S(o["ordinal"]) + " · state=" + S(o["state"]),
            "title: " + S(o["title"]),
            "body: " + S(o["body"]),
            "rationale: rule=" + S(ra?["rule"]) + " rule_id=" + S(ra?["rule_id"]) + " basis=" + S(ra?["basis"]) + " why=" + S(ra?["why"]) + " path=" + S(ra?["path"]),
            "tweak=" + (o["tweak"] is JsonObject t ? t.ToJsonString() : "null") + " · tweak_digest=" + S(o["tweak_digest"])
        };
        foreach (var r in (o["source_refs"] as JsonArray) ?? new JsonArray())
        {
            if (r is not JsonObject ro) continue;
            lines.Add("source_ref: source_id=" + S(ro["source_id"]) + " kind=" + S(ro["kind"]) + " ref=" + S(ro["ref"]) +
                " v" + S(ro["version"]) + " digest=" + S(ro["digest"]) + " path=" + S(ro["path"]));
        }
        lines.Add("source_digest=" + S(o["source_digest"]) + " · base_digest=" + S(o["base_digest"]) + " · render_digest=" + S(o["render_digest"]));
        CardDetailText.Text = string.Join("\n", lines);
        // 预填该卡当前 tweak，便于只改字段后提交
        var tw = o["tweak"] as JsonObject;
        TitleBox.Text = tw is null ? "" : S(tw["title"]);
        BodyBox.Text = tw is null ? "" : S(tw["body"]);
        PrefixBox.Text = tw is null ? "" : S(tw["prefix"]);
        SuffixBox.Text = tw is null ? "" : S(tw["suffix"]);
        var em = tw is null ? "" : S(tw["emphasis"]);
        EmphasisBox.SelectedIndex = em == "strong" ? 1 : (em == "em" ? 2 : 0);
    }

    private JsonObject BuildTweak()
    {
        var t = new JsonObject();
        if (!string.IsNullOrWhiteSpace(TitleBox.Text)) t["title"] = TitleBox.Text;
        if (!string.IsNullOrWhiteSpace(BodyBox.Text)) t["body"] = BodyBox.Text;
        if (!string.IsNullOrWhiteSpace(PrefixBox.Text)) t["prefix"] = PrefixBox.Text;
        if (!string.IsNullOrWhiteSpace(SuffixBox.Text)) t["suffix"] = SuffixBox.Text;
        var em = EmphasisBox.SelectedIndex == 1 ? "strong" : (EmphasisBox.SelectedIndex == 2 ? "em" : "");
        if (em.Length > 0) t["emphasis"] = em;
        return t;
    }

    private bool EnsureWritable()
    {
        if (AppServices.Cards is null) return false;
        if (_deckId.Length == 0) { StatusText.Text = "请先加载卡片组"; return false; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "写操作需先勾选「确认写入」（零副作用）"; return false; }
        return true;
    }

    private void OnTweak(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_selectedCard.Length == 0) { StatusText.Text = "请先在卡片序列里选一张卡"; return; }
        var t = BuildTweak();
        if (t.Count == 0) { StatusText.Text = "tweak 至少填 title/body/prefix/suffix/emphasis 之一；清除用 reset"; return; }
        var res = AppServices.Cards!.Tweak(_deckId, _selectedCard, t, true, _currentDigest);
        HandleWrite(res, "已逐张微调 " + _selectedCard + "（source_refs/source_digest/rule 保留；其他卡不动）");
    }

    private void OnReset(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_selectedCard.Length == 0) { StatusText.Text = "请先在卡片序列里选一张卡"; return; }
        var res = AppServices.Cards!.Reset(_deckId, _selectedCard, true, _currentDigest);
        HandleWrite(res, "已还原 " + _selectedCard + " 到 canonical 文本（来源链不变；其他卡不动）");
    }

    private void OnReproject(object sender, RoutedEventArgs e)
    {
        if (AppServices.Cards is null) return;
        if (_deckId.Length == 0) { StatusText.Text = "请先加载卡片组"; return; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "重投影需要先勾选「确认写入」（零副作用）"; return; }
        var res = AppServices.Cards.Reproject(_deckId, true, _currentDigest);
        HandleWrite(res, "已重投影（保留 tweak；只更新 changed/added/removed；fresh 卡字节不变；旧 deck 快照保留）");
    }

    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (AppServices.Cards is null) return;
        if (_deckId.Length == 0) { StatusText.Text = "请先加载卡片组"; return; }
        if (_previousDigest.Length > 0 && _previousDigest != _currentDigest)
        {
            var res = AppServices.Cards.Diff(_deckId, _previousDigest, _deckId, null);
            if (res.Result is JsonObject d)
            {
                RenderDiff(d);
                StatusText.Text = "差异：history " + Short(_previousDigest) + " → 当前 " + Short(_currentDigest);
                return;
            }
            ErrorText.Text = Err(res);
        }
        RenderDiff(_lastDiff);
        StatusText.Text = _lastDiff is null ? "没有差异数据（先加载卡片组或重投影）" : "差异：当前记录 → 预期（pending；重投影后应用）";
    }

    private void RenderDiff(JsonObject? diff)
    {
        DiffList.Items.Clear();
        if (diff is null) return;
        var sm = diff["summary"] as JsonObject;
        foreach (var a in (diff["added"] as JsonArray) ?? new JsonArray())
        {
            if (a is not JsonObject o) continue;
            DiffList.Items.Add("[ADDED] + " + S(o["card_id"]) + " · role=" + S(o["role"]) + " · ordinal=" + S(o["ordinal"]));
        }
        foreach (var r in (diff["removed"] as JsonArray) ?? new JsonArray())
        {
            if (r is not JsonObject o) continue;
            DiffList.Items.Add("[REMOVED] - " + S(o["card_id"]) + " · role=" + S(o["role"]) + " · ordinal=" + S(o["ordinal"]));
        }
        foreach (var c in (diff["changed"] as JsonArray) ?? new JsonArray())
        {
            if (c is not JsonObject o) continue;
            var before = o["before"] as JsonObject;
            var after = o["after"] as JsonObject;
            var refs = o["source_refs"] as JsonArray;
            var src = "";
            if (refs is not null && refs.Count > 0 && refs[0] is JsonObject r0) src = " · source=" + S(r0["source_id"]) + " · path=" + S(r0["path"]);
            DiffList.Items.Add("[CHANGED] ~ " + S(o["card_id"]) + " · role=" + S(o["role"]) + " · before=" + S(before?["title"]) + " / " + S(before?["body"]) +
                " · after=" + S(after?["title"]) + " / " + S(after?["body"]) + " · before_digest=" + Short(S(o["before_digest"])) +
                " · after_digest=" + Short(S(o["after_digest"])) + src);
        }
        var diffDigest = Short(S(diff["diff_digest"]));
        DiffList.Items.Add("[UNCHANGED] " + S(sm?["unchanged"]) + " 张未变 · diff_digest=" + diffDigest);
        StatusText.Text = "diff：changed=" + S(sm?["changed"]) + " added=" + S(sm?["added"]) + " removed=" + S(sm?["removed"]) +
            " unchanged=" + S(sm?["unchanged"]) + " · diff_digest=" + diffDigest + "（行首 [ADDED]/[REMOVED]/[CHANGED]/[UNCHANGED] 文字标记）";
    }

    private void HandleWrite(CoreResponse res, string okMessage)
    {
        if (res.Result is not JsonObject op)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "写操作失败（未写入/按核心错误零写入）";
            return;
        }
        ErrorText.Text = "";
        var previous = S(op["previous_deck_digest"]);
        if (previous.Length > 0) _previousDigest = previous;
        var changed = (op["changed"] as JsonArray)?.Count ?? 0;
        StatusText.Text = okMessage + " · changed=" + changed + " · added=" + ((op["added"] as JsonArray)?.Count ?? 0) +
            " · removed=" + ((op["removed"] as JsonArray)?.Count ?? 0) + " · untouched=" + S(op["untouched"]) +
            " · deck_digest=" + Short(S(op["deck_digest"])) + (op["already"]?.GetValue<bool>() == true ? " · already（幂等，未写盘）" : "");
        RefreshList();
        LoadDeck();
        if (op["diff"] is JsonObject d) RenderDiff(d);
    }
}
