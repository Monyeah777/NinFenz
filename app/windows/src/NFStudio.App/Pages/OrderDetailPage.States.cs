using Microsoft.UI.Xaml;
using NFStudio.App.Controls;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;
namespace NFStudio.App.Pages;
public sealed partial class OrderDetailPage
{
    private void ShowLoading() { ErrorState.Hide(); DetailContent.Visibility = Visibility.Collapsed; LoadingState.Show(PageStates.OrderDetailLoading()); }
    private bool HasSnapshot => DetailRegion.Tag is string path && path == _path;
    private void ShowReadFailure(PageStateView state)
    {
        PageStateBinder.Pause(LoadingState, DetailRegion, HasSnapshot, StatusText);
        ErrorState.Show(state);
        ErrorState.StartBringIntoView();
    }
    private void ShowDetail(OrderDetailViewModel vm)
    {
        PageStateBinder.Resume(LoadingState, ErrorState, DetailRegion, _path);
        DetailContent.Visibility = Visibility.Visible;
        ApplyDetail(vm);
        BindChain(vm);
        ContinueButton.Content = OrderChainStepper.ContinueLabel(ContinueButton, vm);
    }
    private void BindChain(OrderDetailViewModel vm) => OrderChain.SetSteps(vm.View is null ? Array.Empty<OrderChainStepView>() : OrderChainPresentation.Build(vm.View));
    private void OnStateAction(object? sender, EventArgs e) { if (ErrorState.State is { Kind: PageStateKind.Error }) Load(_svc.Orders, _svc.Error); }
    private void ContinueChain() { if (_detailVm?.View is not { } view) return; if (OrderChainPresentation.FindCurrent(view) is { } step) BringStepIntoView(step.Key); }
    private void BringStepIntoView(string key) => OrderChainStepper.Reveal(key switch
    {
        "input" => InputsList, "recipe" => RecipeText, "run" or "output" => RunsList, "deliver" => TargetsList, _ => null
    });
}
