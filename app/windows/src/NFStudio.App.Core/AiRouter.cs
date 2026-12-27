namespace NFStudio.App.Core;

public sealed record AiModelOption(string Id, decimal Quality, decimal CostPerCall, int LatencyMs);

/// <summary>本机日预算；不持久化，不联网。</summary>
public sealed class AiBudgetLedger
{
    public decimal DailyLimit { get; }
    private DateOnly _day;
    private decimal _spent;

    public AiBudgetLedger(decimal dailyLimit)
    {
        DailyLimit = dailyLimit;
        _day = DateOnly.FromDateTime(DateTime.Now);
    }

    public decimal Remaining
    {
        get
        {
            Roll();
            return Math.Max(0, DailyLimit - _spent);
        }
    }

    public bool CanSpend(decimal cost) => cost <= Remaining;

    public void Record(decimal cost)
    {
        Roll();
        _spent += cost;
    }

    private void Roll()
    {
        var today = DateOnly.FromDateTime(DateTime.Now);
        if (today != _day) { _day = today; _spent = 0; }
    }
}

/// <summary>可选模型路由：质量/成本/延迟 Pareto，失败回退；预算不足即停。</summary>
public sealed class AiRouter
{
    private readonly IReadOnlyList<AiModelOption> _models;
    private readonly AiBudgetLedger _budget;
    private readonly Func<AiModelOption, IAiProvider> _factory;

    public AiRouter(IReadOnlyList<AiModelOption> models, AiBudgetLedger budget, Func<AiModelOption, IAiProvider> factory)
    {
        _models = models;
        _budget = budget;
        _factory = factory;
    }

    public async Task<AiResult> CompleteAsync(string system, string prompt, CancellationToken cancellationToken = default)
    {
        var candidates = _models
            .OrderByDescending(m => m.Quality)
            .ThenBy(m => m.CostPerCall)
            .ThenBy(m => m.LatencyMs)
            .Where(m => _budget.CanSpend(m.CostPerCall))
            .ToList();
        if (candidates.Count == 0)
            return new AiResult(false, "", CoreUxText.Get("UxCode_CoreB_AiRouter_001"));
        var errors = new List<string>();
        foreach (var model in candidates)
        {
            var result = await _factory(model).CompleteAsync(system, prompt, cancellationToken);
            if (result.Ok)
            {
                _budget.Record(model.CostPerCall);
                return result;
            }
            errors.Add(model.Id + ": " + result.Error);
        }
        return new AiResult(false, "", CoreUxText.Get("UxCode_CoreB_AiRouter_002") + string.Join(" | ", errors));
    }
}
