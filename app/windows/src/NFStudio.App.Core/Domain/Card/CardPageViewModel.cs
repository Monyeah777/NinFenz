using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Card;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案。</summary>
public sealed class CardCall<T> where T : class
{
    public CardCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：CardPage 的 typed view model。页面只调用它；它原样转发 CardService 调用并把响应解析为 typed view。</summary>
public sealed class CardPageViewModel
{
    private readonly CardService _service;

    public CardPageViewModel(CardService service) { _service = service; }

    public string Root => _service.Root;

    public CardCall<CardListView> List()
    {
        var response = _service.List();
        return new CardCall<CardListView>(CardViewParser.List(response), response);
    }

    public CardCall<CardRuleView> RuleShow(string id)
    {
        var response = _service.RuleShow(id);
        return new CardCall<CardRuleView>(CardViewParser.Rule(response), response);
    }

    public CardCall<CardDeckView> Show(string id)
    {
        var response = _service.Show(id);
        return new CardCall<CardDeckView>(CardViewParser.Show(response), response);
    }

    public CardCall<CardDiffView> Diff(string fromId, string? fromDigest, string toId, string? toDigest)
    {
        var response = _service.Diff(fromId, fromDigest, toId, toDigest);
        return new CardCall<CardDiffView>(CardViewParser.Diff(response), response);
    }

    public CardCall<CardWriteView> Reproject(string id, bool confirm, string? expectDeckDigest = null)
    {
        var response = _service.Reproject(id, confirm, expectDeckDigest);
        return new CardCall<CardWriteView>(CardViewParser.Write(response), response);
    }

    public CardCall<CardWriteView> Tweak(string id, string cardId, CardTweakDraft tweak, bool confirm, string? expectDeckDigest = null)
    {
        var response = _service.Tweak(id, cardId, CardRequestJson.Tweak(tweak), confirm, expectDeckDigest);
        return new CardCall<CardWriteView>(CardViewParser.Write(response), response);
    }

    public CardCall<CardWriteView> Reset(string id, string cardId, bool confirm, string? expectDeckDigest = null)
    {
        var response = _service.Reset(id, cardId, confirm, expectDeckDigest);
        return new CardCall<CardWriteView>(CardViewParser.Write(response), response);
    }
}
