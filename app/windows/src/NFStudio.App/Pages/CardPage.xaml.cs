using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Card;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-31 长文→图文卡片 Studio 页：card-rule-list/rule-show、card-list/show/history/diff 只读；card-reproject/tweak/reset 写（需勾选确认）。
/// 卡片序列：封面 cover → 一卡一点 point（title/body 来自 V6-26 point）→ 末尾 sources 来源脚注；每张卡显示 [fresh]/[OUTDATED]/[CHANGED]/[ADDED]/[REMOVED] 文字标记。
/// 选中一张卡显示 rationale（rule/basis/why/rule_id）+ source_refs（source_id/point/version/digest/path）+ tweak/tweak_digest/render_digest/base_digest。
/// 全部经 CardService 调同一 core op（与 CLI/MCP 同 deck_digest/diff_digest）；键盘：列表回车；按钮 AccessKey；读屏 AutomationProperties.Name/LiveSetting；不只颜色。
/// 调用链：CardService（card-show / card-diff / card-reproject / card-tweak / card-reset 等核心 op）。本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class CardPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private CardPageViewModel? _vm;
    private string _deckId = "";
    private string _currentDigest = "";
    private string _previousDigest = "";
    private readonly List<string> _cardIds = new();
    private readonly List<CardItemView> _cards = new();
    private string _selectedCard = "";
    private CardDiffView? _lastDiff;

    public CardPage()
    {
        InitializeComponent();
        EmphasisBox.Items.Add(UxText.Get("UxCode_Card_EmphasisNone"));
        EmphasisBox.Items.Add("strong");
        EmphasisBox.Items.Add("em");
        EmphasisBox.SelectedIndex = 0;
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _vm = _svc.Cards is null ? null : new CardPageViewModel(_svc.Cards);
        RootText.Text = UxText.Format("UxCode_Card_RootTextFormat",
            _svc.Cards?.Root ?? UxText.Get("UxCode_Card_RootNotReady"));
        RefreshList();
    }


    private void RefreshList()
    {
        if (_svc.Cards is null || _vm is null)
        {
            StatusText.Text = UxText.Format("UxCode_Card_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Card_TryAgainLater"));
            return;
        }
        DeckList.Items.Clear();
        var res = _vm.List();
        if (res.Value is not { } list)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_Card_ReadDeckListFailed");
            return;
        }
        foreach (var deck in list.Decks) DeckList.Items.Add(CardPageText.DeckLine(deck));
        StatusText.Text = CardPageText.ListStatus(list);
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
        if (_svc.Cards is null || _vm is null) return;
        var res = _vm.RuleShow("one_point_cards");
        if (res.Value is not { } rr)
        {
            ErrorText.Text = Err(res.Response);
            return;
        }
        StatusText.Text = CardPageText.RuleStatus(rr);
    }

    private void LoadDeck()
    {
        if (_svc.Cards is null || _vm is null) return;
        var id = IdFromSelection();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_Card_SelectOrEnterDeckId"); return; }
        var res = _vm.Show(id);
        if (res.Value is not { } sh)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_Card_LoadDeckFailed");
            return;
        }
        ErrorText.Text = "";
        _deckId = id;
        _currentDigest = sh.DeckDigest;
        DeckIdBox.Text = id;
        _lastDiff = sh.Pending;
        CardList.Items.Clear();
        _cardIds.Clear();
        _cards.Clear();
        foreach (var o in sh.Cards)
        {
            _cardIds.Add(o.Id);
            _cards.Add(o);
            CardList.Items.Add(CardPageText.CardLine(o));
        }
        DeckDigestText.Text = CardPageText.DeckDigestLine(sh, _currentDigest);
        if (sh.Issues.Count > 0) ErrorText.Text = CardPageText.IssuesText(sh);
        StatusText.Text = CardPageText.LoadedStatus(sh, id, _cardIds.Count);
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
        CardDetailText.Text = CardPageText.CardDetail(o, _selectedCard);
        // 预填该卡当前 tweak，便于只改字段后提交
        var tw = o.Tweak;
        TitleBox.Text = tw?.Title ?? "";
        BodyBox.Text = tw?.Body ?? "";
        PrefixBox.Text = tw?.Prefix ?? "";
        SuffixBox.Text = tw?.Suffix ?? "";
        var em = tw?.Emphasis ?? "";
        EmphasisBox.SelectedIndex = em == "strong" ? 1 : (em == "em" ? 2 : 0);
    }

    private bool EnsureWritable()
    {
        if (_svc.Cards is null || _vm is null) return false;
        if (_deckId.Length == 0) { StatusText.Text = UxText.Get("UxCode_Card_LoadDeckFirst"); return false; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = UxText.Get("UxCode_Card_ConfirmWriteRequired"); return false; }
        return true;
    }

    private void OnTweak(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_vm is null) return;
        if (_selectedCard.Length == 0) { StatusText.Text = UxText.Get("UxCode_Card_SelectCardFirst"); return; }
        var t = CardTweakDraft.FromInputs(TitleBox.Text, BodyBox.Text, PrefixBox.Text, SuffixBox.Text, EmphasisBox.SelectedIndex);
        if (t.IsEmpty) { StatusText.Text = UxText.Get("UxCode_Card_TweakEmptyError"); return; }
        var res = _vm.Tweak(_deckId, _selectedCard, t, true, _currentDigest);
        HandleWrite(res, UxText.Format("UxCode_Card_TweakedMessageFormat", _selectedCard));
    }

    private void OnReset(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_vm is null) return;
        if (_selectedCard.Length == 0) { StatusText.Text = UxText.Get("UxCode_Card_SelectCardFirst"); return; }
        var res = _vm.Reset(_deckId, _selectedCard, true, _currentDigest);
        HandleWrite(res, UxText.Format("UxCode_Card_ResetMessageFormat", _selectedCard));
    }

    private void OnReproject(object sender, RoutedEventArgs e)
    {
        if (_svc.Cards is null || _vm is null) return;
        if (_deckId.Length == 0) { StatusText.Text = UxText.Get("UxCode_Card_LoadDeckFirst"); return; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = UxText.Get("UxCode_Card_ReprojectConfirmRequired"); return; }
        var res = _vm.Reproject(_deckId, true, _currentDigest);
        HandleWrite(res, UxText.Get("UxCode_Card_ReprojectedMessage"));
    }

    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (_svc.Cards is null || _vm is null) return;
        if (_deckId.Length == 0) { StatusText.Text = UxText.Get("UxCode_Card_LoadDeckFirst"); return; }
        if (_previousDigest.Length > 0 && _previousDigest != _currentDigest)
        {
            var res = _vm.Diff(_deckId, _previousDigest, _deckId, null);
            if (res.Value is { } d)
            {
                RenderDiff(d);
                StatusText.Text = UxText.Format("UxCode_Card_DiffHistoryStatusFormat", CardPageText.Short(_previousDigest), CardPageText.Short(_currentDigest));
                return;
            }
            ErrorText.Text = Err(res.Response);
        }
        RenderDiff(_lastDiff);
        StatusText.Text = _lastDiff is null ? UxText.Get("UxCode_Card_NoDiffData") : UxText.Get("UxCode_Card_PendingDiffStatus");
    }

    private void RenderDiff(CardDiffView? diff)
    {
        DiffList.Items.Clear();
        if (diff is null) return;
        foreach (var line in CardPageText.DiffLines(diff)) DiffList.Items.Add(line);
        StatusText.Text = CardPageText.DiffStatus(diff);
    }

    private void HandleWrite(CardCall<CardWriteView> res, string okMessage)
    {
        if (res.Value is not { } op)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_Card_WriteFailedStatus");
            return;
        }
        ErrorText.Text = "";
        var previous = op.PreviousDeckDigest;
        if (previous.Length > 0) _previousDigest = previous;
        StatusText.Text = CardPageText.WriteStatus(op, okMessage);
        RefreshList();
        LoadDeck();
        if (op.Diff is { } d) RenderDiff(d);
    }
}
