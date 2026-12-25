using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Provider;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案。</summary>
public sealed class ProviderCall<T> where T : class
{
    public ProviderCall(T? value, CoreResponse response) { Value = value; Response = response; }
    public T? Value { get; }
    public CoreResponse Response { get; }
}

/// <summary>A-02：ProviderPage 的 typed view model。页面只调用它；它负责发核心请求并把响应解析为 typed view。</summary>
public sealed class ProviderPageViewModel
{
    private readonly ProviderService _service;

    public ProviderPageViewModel(ProviderService service) { _service = service; }

    public string Root => _service.Root;

    public ProviderCall<ProviderListView> List()
    {
        var response = _service.List();
        return new ProviderCall<ProviderListView>(ProviderParser.ListProviders(response), response);
    }

    public ProviderCall<ProviderCardView> Show(string providerId)
    {
        var response = _service.Show(providerId);
        return new ProviderCall<ProviderCardView>(ProviderParser.ShowProvider(response), response);
    }

    public ProviderCall<ProviderValidateView> Validate(string? cardJson, string? providerId)
    {
        var response = _service.Validate(cardJson, providerId);
        return new ProviderCall<ProviderValidateView>(ProviderParser.ValidateCard(response), response);
    }

    public ProviderCall<ProviderCardView> SaveCard(string cardJson)
    {
        var response = _service.SaveCard(cardJson);
        return new ProviderCall<ProviderCardView>(ProviderParser.SaveCard(response), response);
    }

    public ProviderCall<ProviderPlanView> Plan(string needsJson)
    {
        var response = _service.Plan(needsJson);
        return new ProviderCall<ProviderPlanView>(ProviderParser.Plan(response), response);
    }

    public ProviderCall<ProviderPlanView> PlanFromRequest(string requestJson)
    {
        var response = _service.PlanFromRequest(requestJson);
        return new ProviderCall<ProviderPlanView>(ProviderParser.Plan(response), response);
    }

    public ProviderCall<ProviderPlanView> SavePlan(string needsJson)
    {
        var response = _service.SavePlan(needsJson);
        return new ProviderCall<ProviderPlanView>(ProviderParser.SavePlan(response), response);
    }

    public ProviderCall<ProviderPlanView> ShowPlan(string planId)
    {
        var response = _service.ShowPlan(planId);
        return new ProviderCall<ProviderPlanView>(ProviderParser.ShowPlan(response), response);
    }

    public ProviderCall<ProviderPlanListView> ListPlans()
    {
        var response = _service.ListPlans();
        return new ProviderCall<ProviderPlanListView>(ProviderParser.ListPlans(response), response);
    }

    public ProviderCall<ProviderVerifyView> Verify(string? planId, string? planJson)
    {
        var response = _service.Verify(planId, planJson);
        return new ProviderCall<ProviderVerifyView>(ProviderParser.Verify(response), response);
    }

    public ProviderCall<ProviderAttachView> AttachNeeds(string target, string? taskId, string? recipePath, string needsJson, bool confirm, string reason)
    {
        var response = _service.AttachNeeds(target, taskId, recipePath, needsJson, confirm, reason);
        return new ProviderCall<ProviderAttachView>(ProviderParser.AttachNeeds(response), response);
    }
}
